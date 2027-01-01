/* ==========================================================================
   editor.js — Trình soạn chương 3 cột (#/chapters/{chapter_id}/edit)
   ========================================================================== */

let _activeEditorKeyHandler = null;
let _activeEditorBeforeUnload = null;
let _activeEditorVisibilityHandler = null;
let _activeEditorFocusHandler = null;
let _activeEditorResizeHandler = null;
let _activeEditorStorageHandler = null;
let _activeDraftWriteTimer = null;
let _activeAutosaveTimer = null;
let _activeEditorSelectionHandler = null;
let _editorLoadGen = 0;
let _editorState = null;
let _activeOutlineObserver = null;
let _activeEditorScrollHandler = null;
const _EDITOR_AUTOSAVE_MS = 20000;
const _refineAnchorsByChapter = new Map();

/**
 * Tách văn bản thành các đoạn khớp đúng _PARAGRAPH_RE = /[^\n]+/g của chapter_diff.py.
 * Giữ nguyên leadingSep, seps, trailingSep để ghép lại đúng từng ký tự.
 */
function _splitPaperDocument(rawText) {
  const src = typeof rawText === "string" ? rawText : "";
  const re = /[^\n]+/g;
  const spans = [];
  let match;
  while ((match = re.exec(src)) !== null) {
    let seg = match[0];
    const start = match.index;
    let end = start + seg.length;
    if (seg.endsWith("\r")) {
      seg = seg.slice(0, -1);
      end -= 1;
    }
    if (!seg) continue;
    spans.push({ text: seg, start, end });
  }
  if (spans.length === 0) {
    return {
      isEmptyDoc: true,
      leadingSep: src,
      paras: [""],
      seps: [],
      trailingSep: "",
      offsets: [{ utf16Start: 0, utf16End: 0 }],
    };
  }
  const paras = [];
  const seps = [];
  const offsets = [];
  const leadingSep = src.slice(0, spans[0].start);
  for (let i = 0; i < spans.length; i += 1) {
    paras.push(spans[i].text);
    offsets.push({ utf16Start: spans[i].start, utf16End: spans[i].end });
    if (i < spans.length - 1) {
      seps.push(src.slice(spans[i].end, spans[i + 1].start));
    }
  }
  const trailingSep = src.slice(spans[spans.length - 1].end);
  return {
    isEmptyDoc: false,
    leadingSep,
    paras,
    seps,
    trailingSep,
    offsets,
  };
}

function _joinPaperDocument(doc) {
  if (!doc) return "";
  if (doc.isEmptyDoc) {
    const first = doc.paras && doc.paras.length > 0 ? String(doc.paras[0] || "") : "";
    if (!first && (!doc.paras || doc.paras.length === 1)) {
      return typeof doc.leadingSep === "string" ? doc.leadingSep : "";
    }
  }
  const paras = Array.isArray(doc.paras) ? doc.paras : [];
  if (paras.length === 0) {
    return (typeof doc.leadingSep === "string" ? doc.leadingSep : "") +
      (typeof doc.trailingSep === "string" ? doc.trailingSep : "");
  }
  const seps = Array.isArray(doc.seps) ? doc.seps : [];
  let out = typeof doc.leadingSep === "string" ? doc.leadingSep : "";
  for (let i = 0; i < paras.length; i += 1) {
    out += String(paras[i] == null ? "" : paras[i]);
    if (i < paras.length - 1) {
      out += seps[i] !== undefined ? seps[i] : "\n\n";
    }
  }
  out += typeof doc.trailingSep === "string" ? doc.trailingSep : "";
  return out;
}

function _extractRefineChangedItems(refineView) {
  const out = [];
  if (!refineView || !refineView.diff || !Array.isArray(refineView.diff.blocks)) {
    return out;
  }
  for (const blk of refineView.diff.blocks) {
    if (!blk || blk.kind === "equal") continue;
    _appendRefineChanges(out, blk);
  }
  return out;
}

function _appendRefineChanges(out, blk) {
  const leftParas = Array.isArray(blk.left_paragraphs) ? blk.left_paragraphs : [];
  const rightParas = Array.isArray(blk.right_paragraphs) ? blk.right_paragraphs : [];
  const pairCount = Math.min(leftParas.length, rightParas.length);
  for (let k = 0; k < pairCount; k += 1) {
    const oldText = leftParas[k].map((seg) => (seg && seg.text) || "").join("");
    const newText = rightParas[k].map((seg) => (seg && seg.text) || "").join("");
    if (oldText !== newText && newText) {
      out.push({ oldText, newText });
    }
  }
  if (rightParas.length > leftParas.length) {
    for (let k = pairCount; k < rightParas.length; k += 1) {
      const newText = rightParas[k].map((seg) => (seg && seg.text) || "").join("");
      if (newText) {
        out.push({ oldText: "", newText });
      }
    }
  }
}

function _formatVersionSourceLabel(ver, allVersionsById) {
  if (!ver) return "";
  const src = String(ver.source || "");
  if (typeof _uiGetMessage === "function") {
    if (src === "manual") return _uiGetMessage("w_ver_src_manual").title;
    if (src === "ai_draft") return _uiGetMessage("w_ver_src_draft").title;
    if (src === "ai_refine") return _uiGetMessage("w_ver_src_refine").title;
    if (src === "ai_patch") return _uiGetMessage("w_ver_src_patch").title;
    if (src === "restore") {
      const tStr = ver.restored_from_created_at
        ? formatTimeVi(ver.restored_from_created_at)
        : ver.restored_from_chapter_version_id &&
            allVersionsById &&
            allVersionsById.has(Number(ver.restored_from_chapter_version_id))
          ? formatTimeVi(allVersionsById.get(Number(ver.restored_from_chapter_version_id)).created_at)
          : formatTimeVi(ver.created_at);
      return _uiGetMessage("w_ver_src_restore", { time: tStr }).title;
    }
  }
  return {
    manual: "Bạn viết tay",
    ai_draft: "AI viết",
    ai_refine: "Sửa văn",
    ai_patch: "Vá từng chỗ",
    restore: "Khôi phục",
  }[src] || "Bản lưu";
}

const _EDITOR_STEP_WORDS =
  typeof _UI_STEP_ACTION_WORDS === "object" && _UI_STEP_ACTION_WORDS
    ? _UI_STEP_ACTION_WORDS
    : {
        outlining: "lập dàn ý",
        briefing: "chuẩn bị cảnh",
        drafting: "viết",
        refining: "sửa văn",
        summarizing: "ghi biên niên",
        updating_state: "cập nhật sổ truyện",
      };

function _getChapterDraftKey(chapterId) {
  return `novelapp_chapter_draft_${chapterId}`;
}

// Mỗi chương giữ được nhiều bản nháp, cũ trước mới sau: mỗi lần mở trang chỉ ghi vào bản của mình (draft_token)
function _readChapterDrafts(chapterId) {
  try {
    // Bản nháp ghi trước đây là một đối tượng, không phải danh sách
    const parsed = [JSON.parse(localStorage.getItem(_getChapterDraftKey(chapterId)))].flat();
    return parsed.filter((d) => d && typeof d.content === "string");
  } catch (_e) {
    return [];
  }
}

/** Ghi cả danh sách trong một lần: không đủ chỗ thì danh sách cũ còn nguyên và trả về false. */
function _writeChapterDrafts(chapterId, drafts) {
  try {
    if (JSON.stringify(drafts) === JSON.stringify(_readChapterDrafts(chapterId))) return true;
    if (drafts.length) localStorage.setItem(_getChapterDraftKey(chapterId), JSON.stringify(drafts));
    else localStorage.removeItem(_getChapterDraftKey(chapterId));
    return true;
  } catch (_e) {
    return false;
  }
}

const _WRITING_PANE_WIDTHS_KEY = "novelapp_writing_pane_widths";
const _DEFAULT_TOC_W = 236;
const _DEFAULT_SIDE_W = 300;
const _MIN_TOC_W = 180;
const _MIN_PAPER_W = 340;
const _MIN_SIDE_W = 280;

function _clampWritingPaneWidths(tocW, sideW, viewportW = null) {
  let toc = Number.isFinite(Number(tocW)) ? Math.round(Number(tocW)) : _DEFAULT_TOC_W;
  let side = Number.isFinite(Number(sideW)) ? Math.round(Number(sideW)) : _DEFAULT_SIDE_W;
  if (toc < _MIN_TOC_W) toc = _MIN_TOC_W;
  if (side < _MIN_SIDE_W) side = _MIN_SIDE_W;
  const totalW =
    typeof viewportW === "number" && viewportW > 0
      ? viewportW
      : typeof window !== "undefined" && typeof window.innerWidth === "number" && window.innerWidth > 0
        ? window.innerWidth
        : 1360;
  const avail = totalW - 64 - 12;
  if (avail >= _MIN_TOC_W + _MIN_PAPER_W + _MIN_SIDE_W) {
    const maxToc = Math.max(_MIN_TOC_W, avail - _MIN_PAPER_W - side);
    if (toc > maxToc) toc = maxToc;
    const maxSide = Math.max(_MIN_SIDE_W, avail - _MIN_PAPER_W - toc);
    if (side > maxSide) side = maxSide;
  }
  return { toc, side };
}

function _readWritingPaneWidths() {
  try {
    const raw = localStorage.getItem(_WRITING_PANE_WIDTHS_KEY);
    if (!raw) return { toc: _DEFAULT_TOC_W, side: _DEFAULT_SIDE_W };
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") {
      return { toc: _DEFAULT_TOC_W, side: _DEFAULT_SIDE_W };
    }
    const toc = Number(parsed.toc);
    const side = Number(parsed.side);
    if (!Number.isFinite(toc) || !Number.isFinite(side) || toc <= 0 || side <= 0) {
      return { toc: _DEFAULT_TOC_W, side: _DEFAULT_SIDE_W };
    }
    return _clampWritingPaneWidths(toc, side);
  } catch (_e) {
    return { toc: _DEFAULT_TOC_W, side: _DEFAULT_SIDE_W };
  }
}

function _writeWritingPaneWidths(widths) {
  const clamped = _clampWritingPaneWidths(widths.toc, widths.side);
  try {
    localStorage.setItem(_WRITING_PANE_WIDTHS_KEY, JSON.stringify(clamped));
  } catch (_e) {
    // Bỏ qua
  }
  return clamped;
}

function _applyWritingPaneWidths(widths) {
  const clamped = _clampWritingPaneWidths(widths.toc, widths.side);
  const styleEl = document.getElementById("writing-pane-widths-style");
  if (styleEl) {
    styleEl.textContent = `.w-grid { --toc-w: ${clamped.toc}px; --side-w: ${clamped.side}px; }`;
  }
  return clamped;
}

function _replaceCharacterIdsWithNames(rawText, characters) {
  const text = String(rawText ?? "");
  if (!text || !Array.isArray(characters) || characters.length === 0) return text;
  const byId = new Map();
  for (const ch of characters) {
    if (ch && ch.id != null && ch.name) {
      byId.set(String(ch.id), String(ch.name));
    }
  }
  return text.replace(/\bC-(\d+)\b/g, (match, idStr) => byId.get(idStr) || match);
}

function _buildWritingTocLegend() {
  const legend = document.createElement("div");
  legend.className = "toc-legend";
  const items = [
    ["done", "Đã viết"],
    ["hand", "Bạn đã sửa tay"],
    ["issue", "Còn việc cần xem"],
    ["run", "Lượt viết đang chạy"],
    ["wait", "Dàn ý chờ bạn duyệt"],
    ["err", "Lượt viết dừng vì lỗi"],
    ["todo", "Chưa viết"],
  ];
  for (const [st, label] of items) {
    const row = document.createElement("span");
    const mk = _uiCreateChapterStatusMark(st, st === "issue" ? 1 : 0);
    row.appendChild(mk.node);
    row.appendChild(document.createTextNode(label));
    legend.appendChild(row);
  }
  return legend;
}

const _CONTEXT_PACK_SECTION_LABELS = {
  setting_clauses: "Câu dặn bối cảnh",
  setting_profile: "Bối cảnh",
  narrative_pov: "Ngôi kể",
  fixed_facts: "Điều luôn đúng",
  address_terms: "Xưng hô (cách chính)",
  outline: "Dàn ý đã duyệt",
  address_term_variants: "Xưng hô (cách khác, ghi chú)",
  characters: "Nhân vật",
  plot_threads: "Tuyến truyện đang mở",
  now: "Bây giờ",
  direction: "Định hướng của tác giả",
  story_events: "Sự kiện gần",
  chapter_one_lines: "Các chương trước (một dòng)",
  chapter_summaries: "Tóm tắt chương gần",
  previous_chapter_tail: "Đoạn cuối chương trước",
  lore_entries: "Sổ thiết lập",
  foreshadows: "Phục bút cần nhớ",
};

function _formatThousandDotsVi(n) {
  const num = Math.trunc(Number(n) || 0);
  return String(num).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

/** row là dòng của chương trong tổng quan sách. Số trên nút gồm cả đề xuất chờ duyệt, nên rê chuột thì nói rõ từng loại. */
function _updateFindingsButtonUi(findingsBtn, row) {
  if (!findingsBtn) return;
  const n = Number(row?.work_count || 0);
  const parts = [
    ["ed_work_findings", Number(row?.open_finding_count || 0)],
    ["ed_work_pending", Number(row?.pending_proposal_count || 0)],
  ].filter(([, k]) => k > 0);
  const detail = parts.map(([key, k]) => _uiGetMessage(key, { k }).title).join(" và ");
  findingsBtn.title = detail;
  findingsBtn.replaceChildren();
  findingsBtn.appendChild(_uiCreateIcon("i-check-doc", "ic ic-sm"));
  const label = document.createElement("span");
  label.className = "bar-label";
  label.textContent = "Kiểm tra";
  findingsBtn.appendChild(label);
  if (n > 0) {
    findingsBtn.classList.add("has-work");
    const badgeSpan = document.createElement("span");
    badgeSpan.className = "count";
    badgeSpan.appendChild(document.createTextNode(String(n)));
    const sr = document.createElement("span");
    sr.className = "sr";
    sr.textContent = " việc cần xem";
    badgeSpan.appendChild(sr);
    findingsBtn.appendChild(badgeSpan);
    findingsBtn.setAttribute("aria-label", `Kiểm tra, ${detail || `${n} việc cần xem`}`);
  } else {
    findingsBtn.classList.remove("has-work");
    findingsBtn.removeAttribute("aria-label");
  }
}

/** Mục lục của trang viết và trang đọc; mode "edit" hay "read" là trang mở ra khi bấm một chương. */
function _buildChapterToc({
  chapterId,
  mode,
  getTitle,
  bookOverview,
  bookChapters,
  topNode = null,
  bottomNode = null,
}) {
  const chapCol = document.createElement("aside");
  chapCol.className = "toc";
  chapCol.setAttribute("aria-label", "Mục lục");

  const tocHead = document.createElement("div");
  tocHead.className = "toc-h";
  const tocTitle = document.createElement("span");
  tocTitle.className = "label-sm";
  tocTitle.textContent = "Mục lục";
  tocHead.appendChild(tocTitle);
  if (typeof _uiCreateInfoButton === "function") {
    tocHead.appendChild(_uiCreateInfoButton("w_toc", "Mục lục"));
  }
  const tocSpacer = document.createElement("span");
  tocSpacer.className = "spacer";
  tocHead.appendChild(tocSpacer);
  const tocCloseBtn = document.createElement("button");
  tocCloseBtn.type = "button";
  tocCloseBtn.className = "btn btn-sm btn-icon only-narrow";
  tocCloseBtn.setAttribute("aria-label", "Đóng mục lục");
  tocCloseBtn.appendChild(_uiCreateIcon("i-x", "ic ic-sm"));
  tocCloseBtn.addEventListener("click", () => {
    chapCol.classList.remove("is-open");
    if (typeof _uiSyncScrim === "function") _uiSyncScrim();
  });
  tocHead.appendChild(tocCloseBtn);
  chapCol.appendChild(tocHead);
  if (topNode) chapCol.appendChild(topNode);

  const tocItems = new Map();
  const buildTocChapterButton = (c) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    const isCurrent = Number(c.id) === Number(chapterId);
    const st = String(c.status_label || (c.has_text ? "done" : "todo"));
    li.dataset.stop = isCurrent ? "now" : st === "wait" || st === "todo" ? st : "done";
    btn.className = `toc-ch${st === "todo" ? " todo" : ""}`;
    if (isCurrent) {
      btn.setAttribute("aria-current", "true");
    }
    const noSpan = document.createElement("span");
    noSpan.className = "no editor-chapter-number";
    noSpan.textContent = String(c.number);
    const ttSpan = document.createElement("span");
    ttSpan.className = "tt";
    ttSpan.textContent = (isCurrent ? getTitle() : c.title) || `Chương ${c.number}`;
    const mk = _uiCreateChapterStatusMark(st, c.work_count || 0);
    btn.appendChild(noSpan);
    btn.appendChild(ttSpan);
    btn.appendChild(mk.node);
    const sr = document.createElement("span");
    sr.className = "sr";
    sr.textContent = `, ${mk.text}`;
    btn.appendChild(sr);
    btn.addEventListener("click", () => {
      chapCol.classList.remove("is-open");
      if (typeof _uiSyncScrim === "function") _uiSyncScrim();
      navigateTo(`#/chapters/${c.id}/${mode}`);
    });
    li.appendChild(btn);
    tocItems.set(Number(c.id), li);
    return li;
  };

  if (bookOverview && bookOverview.has_acts && Array.isArray(bookOverview.plot_units)) {
    const groups = bookOverview.plot_units.slice();
    const unassigned = bookOverview.unassigned_chapters;
    if (Array.isArray(unassigned) && unassigned.length > 0) {
      groups.push({
        display_title: "Chưa thuộc hồi nào",
        chapter_span_label: `${unassigned.length} chương`,
        chapters: unassigned,
      });
    }
    for (const act of groups) {
      const actChaps = Array.isArray(act.chapters) ? act.chapters : [];
      const containsCur = actChaps.some((c) => Number(c.id) === Number(chapterId));
      const grp = document.createElement("div");
      grp.className = `toc-grp${containsCur ? " is-open" : ""}`;
      const actBtn = document.createElement("button");
      actBtn.type = "button";
      actBtn.className = "toc-act";
      actBtn.setAttribute("aria-expanded", containsCur ? "true" : "false");
      actBtn.appendChild(_uiCreateIcon("i-chev", "ic ic-sm chev"));
      const txtDiv = document.createElement("div");
      txtDiv.appendChild(
        document.createTextNode(act.display_title || act.title || `Hồi ${act.act_number}`)
      );
      if (act.chapter_span_label) {
        const sm = document.createElement("small");
        sm.textContent = act.chapter_span_label;
        txtDiv.appendChild(sm);
      }
      actBtn.appendChild(txtDiv);
      actBtn.addEventListener("click", () => {
        const open = grp.classList.toggle("is-open");
        actBtn.setAttribute("aria-expanded", open ? "true" : "false");
      });
      const ol = document.createElement("ol");
      _uiMakeRiver(ol);
      for (const c of actChaps) ol.appendChild(buildTocChapterButton(c));
      grp.appendChild(actBtn);
      grp.appendChild(ol);
      chapCol.appendChild(grp);
    }
  } else {
    const flatSource =
      bookOverview && Array.isArray(bookOverview.chapters) && bookOverview.chapters.length > 0
        ? bookOverview.chapters
        : bookChapters;
    const ol = document.createElement("ol");
    ol.className = "toc-flat";
    _uiMakeRiver(ol);
    for (const c of flatSource) ol.appendChild(buildTocChapterButton(c));
    chapCol.appendChild(ol);
  }

  chapCol.appendChild(_buildWritingTocLegend());
  if (bottomNode) chapCol.appendChild(bottomNode);
  return { chapCol, tocItems, buildTocChapterButton };
}

const _isNarrowWritingScreen = () => window.innerWidth < 1100;

/** Nối nút Mục lục với cột mục lục; trả về hàm mở, đóng. */
function _bindTocToggle(tocBtn, grid, chapCol) {
  const setTocOpen = (open) => {
    // Màn hẹp: mục lục là ngăn kéo có lớp phủ; màn rộng: một cột cạnh tờ giấy
    if (_isNarrowWritingScreen()) {
      chapCol.classList.toggle("is-open", open);
      _uiSyncScrim();
    } else {
      grid.classList.toggle("has-toc", open);
      tocBtn.setAttribute("aria-expanded", open ? "true" : "false");
    }
    if (!open) return;
    const here = chapCol.querySelector('[aria-current="true"]');
    if (here) {
      chapCol.scrollTop +=
        here.getBoundingClientRect().top - chapCol.getBoundingClientRect().top - chapCol.clientHeight / 2;
    }
  };
  tocBtn.addEventListener("click", () => {
    const isOpen = _isNarrowWritingScreen()
      ? chapCol.classList.contains("is-open")
      : grid.classList.contains("has-toc");
    setTocOpen(!isOpen);
  });
  return setTocOpen;
}

/** Tranh đầu chương (landscape_view.js): mỗi chương một góc nhìn, mặt trời thấp dần tới chương cuối của hồi. */
function _setChapterLandscape(pageHeadEl, chapter, bookOverview) {
  const actChapters = (bookOverview?.plot_units || [])
    .map((act) => act.chapters || [])
    .find((list) => list.some((c) => Number(c.id) === Number(chapter.id)));
  const actIndex = actChapters ? actChapters.findIndex((c) => Number(c.id) === Number(chapter.id)) : 0;
  pageHeadEl.dataset.chapter = String(chapter.number);
  pageHeadEl.dataset.actPart = String(actChapters?.length > 1 ? actIndex / (actChapters.length - 1) : 0);
}

/** Tên chương đã cuộn qua, hoặc đang viết tập trung, thì thanh công cụ hiện tên chương. */
function _showBarTitleWhenGone(toolbar, nameEl) {
  if (typeof IntersectionObserver !== "function") return;
  new IntersectionObserver(([entry]) => {
    toolbar.classList.toggle("shows-title", !entry.isIntersecting);
  }).observe(nameEl);
}

/** Nút trên thanh: hình kèm chữ; màn hẹp chỉ còn hình, chữ vẫn có cho trình đọc màn hình. */
function _setBarButton(btn, icon, label, iconOnly = false) {
  const text = document.createElement("span");
  text.className = iconOnly ? "sr" : "bar-label";
  text.textContent = label;
  btn.replaceChildren(_uiCreateIcon(icon, "ic ic-sm"), text);
  btn.title = label;
}

/* Chỗ đang xem khi đổi Viết | Đọc. Hai trang chia đoạn khác nhau (trang đọc bỏ dòng trống, gộp các dòng ">" liền nhau),
   nên nhớ bằng vị trí ký tự trong bản chữ gốc, không bằng số đoạn. rows là các khối chữ đang hiện: {el, start, end}. */
let _chapterPlace = null;
let _landedPlace = null;

/** Vị trí ký tự của khối đầu tiên còn thấy dưới thanh công cụ; null khi vẫn đang ở đầu chương. */
function _getPlaceInView(rows, bar) {
  const box = bar.getBoundingClientRect();
  const stuckTop = parseFloat(window.getComputedStyle(bar).top) || 0;
  if (box.top > stuckTop + 1) return null;
  const topOf = (row) => row.el.getBoundingClientRect().top;
  // Vừa đổi trang sang mà chưa cuộn thì trả lại đúng chỗ cũ: cuối chương không cuộn thêm được nên khối đầu tiên còn thấy là khối khác
  const landed = _landedPlace && rows.find((r) => r.end > _landedPlace.at);
  if (landed && Math.abs(topOf(landed) - _landedPlace.top) < 2) return _landedPlace.at;
  const row = rows.find((r) => r.el.getBoundingClientRect().bottom > box.bottom + 24);
  return row ? row.start : null;
}

/** Lấy chỗ vừa nhớ khi đổi trang; mỗi lần chỉ dùng một lượt. */
function _takeChapterPlace(chapterId) {
  const place = _chapterPlace;
  _chapterPlace = null;
  _landedPlace = null;
  return place && place.chapterId === Number(chapterId) ? place.at : null;
}

/** Đang đổi Viết | Đọc thì để yên màn cũ (không bấm được) tới khi màn mới dựng xong, cho khỏi chớp trắng. */
function _keepOldScreen(container) {
  if (!_chapterPlace) return false;
  for (const el of Array.from(container.children)) el.inert = true;
  return true;
}

function _scrollToPlace(at, rows, bar) {
  // Tranh đầu chương đo lại chiều cao sau một nhịp vẽ và đẩy chữ đi, nên cho đo ngay rồi mới cuộn
  window.LandscapeStrip?.sync();
  const row = rows.find((r) => r.end > at) || rows[rows.length - 1];
  if (!row) return;
  const topOf = () => row.el.getBoundingClientRect().top;
  const barTop = parseFloat(window.getComputedStyle(bar).top) || 0;
  window.scrollBy({ top: topOf() - barTop - bar.offsetHeight - 14, behavior: "instant" });
  _landedPlace = { at, top: topOf() };
}

/** Đổi Viết | Đọc mà vẫn ở đoạn đang xem. */
function _switchWriteRead(chapterId, mode, place) {
  _chapterPlace = { chapterId: Number(chapterId), ...place };
  navigateTo(`#/chapters/${chapterId}/${mode}`);
}

/** Công tắc Viết | Đọc ở đầu thanh công cụ; current là "edit" hoặc "read", getPlace trả về chỗ đang xem. */
function _buildWriteReadSwitch(chapterId, current, getPlace) {
  const wrap = document.createElement("div");
  wrap.className = "mode-switch hide-in-focus";
  wrap.setAttribute("role", "group");
  wrap.setAttribute("aria-label", "Viết hay đọc chương này");
  for (const [mode, icon, label] of [["edit", "i-pen", "Viết"], ["read", "i-read", "Đọc"]]) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.title = label;
    btn.appendChild(_uiCreateIcon(icon, "ic ic-sm"));
    const text = document.createElement("span");
    text.className = "bar-label";
    text.textContent = label;
    btn.appendChild(text);
    if (mode === current) btn.setAttribute("aria-current", "page");
    else btn.addEventListener("click", () => _switchWriteRead(chapterId, mode, getPlace()));
    wrap.appendChild(btn);
  }
  return wrap;
}

function _cleanupEditorListeners() {
  if (_activeDraftWriteTimer !== null) {
    clearTimeout(_activeDraftWriteTimer);
    _activeDraftWriteTimer = null;
  }
  if (_activeAutosaveTimer !== null) {
    clearTimeout(_activeAutosaveTimer);
    _activeAutosaveTimer = null;
  }
  if (_activeEditorSelectionHandler && typeof document !== "undefined") {
    document.removeEventListener("selectionchange", _activeEditorSelectionHandler);
    _activeEditorSelectionHandler = null;
  }
  if (_activeEditorScrollHandler) {
    window.removeEventListener("scroll", _activeEditorScrollHandler);
    _activeEditorScrollHandler = null;
  }
  const staleFloat = typeof document !== "undefined" ? document.getElementById("ui-floatbar") : null;
  if (staleFloat) staleFloat.hidden = true;
  if (_activeOutlineObserver) {
    _activeOutlineObserver.disconnect();
    _activeOutlineObserver = null;
  }
  _editorState = null;
  if (typeof globalThis !== "undefined") globalThis._editorState = null;
  if (_activeEditorKeyHandler) {
    window.removeEventListener("keydown", _activeEditorKeyHandler);
    _activeEditorKeyHandler = null;
  }
  if (_activeEditorBeforeUnload) {
    window.removeEventListener("beforeunload", _activeEditorBeforeUnload);
    _activeEditorBeforeUnload = null;
  }
  if (_activeEditorVisibilityHandler && typeof document !== "undefined") {
    document.removeEventListener("visibilitychange", _activeEditorVisibilityHandler);
    _activeEditorVisibilityHandler = null;
  }
  if (_activeEditorFocusHandler) {
    window.removeEventListener("focus", _activeEditorFocusHandler);
    _activeEditorFocusHandler = null;
  }
  if (_activeEditorResizeHandler) {
    window.removeEventListener("resize", _activeEditorResizeHandler);
    _activeEditorResizeHandler = null;
  }
  if (_activeEditorStorageHandler) {
    window.removeEventListener("storage", _activeEditorStorageHandler);
    _activeEditorStorageHandler = null;
  }
  if (typeof _setWritingRunUpdateListener === "function") {
    _setWritingRunUpdateListener(null);
  }
  if (typeof _setWritingRunChapterContext === "function") {
    _setWritingRunChapterContext(null);
  }
  if (typeof stopWritingRunPolling === "function") {
    stopWritingRunPolling();
  }
}

function isEditorDirty() {
  if (_editorState && _editorState.container && _editorState.container.isConnected) {
    return Boolean(_editorState.getIsDirty());
  }
  return false;
}

/** Mở cảnh AI viết, nhớ đoạn đang xem và cột bên để lúc quay về vẫn ở đúng chỗ. */
function showDraftStream(runId, opts = {}) {
  if (!runId) return;
  const getPlace = _editorState && _editorState.getPlace;
  openWritingLive(runId, opts && opts.userTriggered && getPlace ? { kind: "editor", ...getPlace() } : null);
}

/* Chương vừa bấm "Xem AI sẽ nhận gì" ở trang Kiểm tra: vào trang viết thì mở luôn ngăn ấy */
let _packChapterId = null;

function openEditorWithPack(chapterId) {
  _packChapterId = Number(chapterId);
  navigateTo(`#/chapters/${chapterId}/edit`);
}

async function renderEditorScreen(container, chapterId, opts = {}) {
  const wantsPack = _packChapterId === Number(chapterId);
  _packChapterId = null;
  const livePlace = typeof _liveTakeReturn === "function" ? _liveTakeReturn(window.location.hash) : null;
  _cleanupEditorListeners();
  _editorLoadGen += 1;
  const loadGen = _editorLoadGen;
  const routeToken =
    typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;

  const showSkeleton = () =>
    container.replaceChildren(
      typeof _uiCreateSkeletonBlock === "function"
        ? _uiCreateSkeletonBlock("editor")
        : document.createTextNode("")
    );
  const isKept = _keepOldScreen(container);
  if (!isKept) showSkeleton();

  const isStaleLoad = () =>
    loadGen !== _editorLoadGen ||
    !container.isConnected ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);

  let chapter;
  try {
    chapter = await callApi(`/api/chapters/${chapterId}`);
  } catch (e) {
    if (isStaleLoad()) return;
    _uiShowScreenError(container, e, "chương này", () => renderEditorScreen(container, chapterId, opts));
    return;
  }
  if (isStaleLoad()) return;

  if (typeof _writeCurrentBookId === "function") {
    _writeCurrentBookId(chapter.book_id);
  } else if (typeof setCurrentBookId === "function") {
    setCurrentBookId(chapter.book_id);
  }
  if (typeof _writeLastChapterId === "function") {
    _writeLastChapterId(chapter.book_id, chapterId);
  }

  let book = null;
  let bookOverview = null;
  let bookChapters = [];
  let bookCharacters = [];
  let approvedPlan = null;
  let avoidPairs = [];
  let openFindings = [];
  let refineViewData = null;
  let chapterContext = {
    chapter_id: chapterId,
    location: "",
    present_character_ids: [],
    tone: null,
    story_layer: "main",
  };
  try {
    const [bookRes, chapsRes, ctxRes, charsRes, overviewRes, planRes, avoidRes, findingsRes, refineRes] = await Promise.all([
      callApi(`/api/books/${chapter.book_id}`),
      callApi(`/api/books/${chapter.book_id}/chapters`),
      callApi(`/api/chapters/${chapterId}/chapter_context`),
      callApi(
        `/api/books/${chapter.book_id}/characters?include_deleted=true`
      ),
      callApi(`/api/books/${chapter.book_id}/overview`, { silentError: true }).catch(() => null),
      callApi(`/api/chapters/${chapterId}/chapter_plan`, { silentError: true }).catch(() => null),
      callApi(`/api/books/${chapter.book_id}/style_avoid_pairs`, { silentError: true }).catch(() => []),
      callApi(`/api/chapters/${chapterId}/findings?status=open`, { silentError: true }).catch(() => []),
      callApi(`/api/chapters/${chapterId}/refine_view`, { silentError: true }).catch(() => null),
    ]);
    if (isStaleLoad()) return;
    book = bookRes;
    bookOverview = overviewRes && typeof overviewRes === "object" ? overviewRes : null;
    bookChapters = Array.isArray(chapsRes)
      ? chapsRes.filter((c) => c.deleted === 0)
      : [];
    if (ctxRes && typeof ctxRes === "object") {
      chapterContext = ctxRes;
    }
    bookCharacters = Array.isArray(charsRes) ? charsRes : [];
    approvedPlan = planRes && typeof planRes === "object" ? planRes : null;
    avoidPairs = Array.isArray(avoidRes) ? avoidRes : [];
    openFindings = Array.isArray(findingsRes) ? findingsRes : [];
    refineViewData = refineRes && typeof refineRes === "object" ? refineRes : null;
    if (bookOverview && typeof _refreshBookRailOverview === "function") {
      _refreshBookRailOverview(chapter.book_id, bookOverview);
    }
  } catch (e) {
    if (isStaleLoad()) return;
    bookChapters = [];
  }

  let currentContent = "";
  let lastSavedTime = null;
  let currentVersionId = chapter.current_chapter_version_id;
  let currentVersionSource = "";

  if (currentVersionId !== null && currentVersionId !== undefined) {
    try {
      const ver = await callApi(
        `/api/chapters/${chapterId}/chapter_versions/${currentVersionId}`
      );
      if (isStaleLoad()) return;
      currentContent = ver.content || "";
      lastSavedTime = ver.created_at;
      currentVersionSource = ver.source;
    } catch (e) {
      if (isStaleLoad()) return;
      // Không có chữ thì không mở giấy: giấy trống trông như chương chưa viết, gõ vào là lưu đè
      const failed = _uiGetMessage("er_load_failed", { what: `chữ của chương ${chapter.number}` });
      container.replaceChildren(
        _uiRenderMessage({
          kind: "err",
          title: failed.title,
          body: failed.body,
          buttonLabel: failed.button,
          onButton: () => {
            _uiClearApiErrorBanner(true);
            renderEditorScreen(container, chapterId, opts);
          },
        })
      );
      return;
    }
  }

  const syncTopbarTitle = () =>
    updateTopbar({
      visible: true,
      title: `Chương ${chapter.number} · ${chapter.title}`,
      backHash: `#/books/${chapter.book_id}`,
    });
  syncTopbarTitle();

  let isDirty = false;
  let isSaving = false;
  let isRefining = false;
  let saveErrorState = false;
  let dirtyStartedAt = null;
  const makeDraftToken = () => `ed-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const sessionDraftToken = makeDraftToken();
  let conflictState = null;
  let activeChapterRun = null;
  let waitingForRunDone = false;
  let newVersionState = null;
  let showMiddleNotice = false;

  // Tên chương lưu riêng, tách khỏi chữ: tên đã lưu luôn là chapter.title
  let isSavingTitle = false;
  let titleSaveFailed = false;
  let titleSavedAt = null;
  let titleQueue = Promise.resolve(true);
  const cleanTitle = (text) => String(text || "").replace(/\s+/g, " ").trim();
  // Chương tạo trống mang tên tạm này: ô để trống và hiện nó thành chữ mờ
  const placeholderTitle = _uiGetMessage("wz_unnamed").title;
  const getSavedTitle = () => (chapter.title === placeholderTitle ? "" : cleanTitle(chapter.title));
  const isTitleDirty = () => cleanTitle(titleInput.value) !== getSavedTitle();

  let historyOpen = false;
  let contextPackOpen = false;
  let sideOpen = false;
  let selectedVersionId = null;

  _writeChapterDrafts(chapterId, _readChapterDrafts(chapterId).filter((d) => d.content !== currentContent));
  // Bản nháp chờ tác giả quyết, mới nhất trước; khung báo nói về bản đầu tiên
  let pendingDrafts = _readChapterDrafts(chapterId).reverse();
  // Bản nháp do lần mở trang này tạo ra; các bản khác là của thẻ khác, có thể đang được ghi tiếp
  const ownDraftTokens = new Set();
  let isDraftStored = true;
  // Chữ đã lưu ở lần mở trang này thì đã nằm trong Phiên bản, không cần giữ làm bản nháp nữa
  const savedContents = new Set();

  const makeOwnDraft = (content, more = {}) => {
    const draft = {
      content,
      base_chapter_version_id: currentVersionId ?? null,
      saved_at: new Date().toISOString(),
      ...more,
      draft_token: makeDraftToken(),
    };
    ownDraftTokens.add(draft.draft_token);
    return draft;
  };

  /** Đưa bản nháp trong trình duyệt về đúng những gì trang đang giữ; isGone chỉ bản của thẻ khác đã hết việc. */
  const storeDrafts = (isGone = () => false) => {
    clearTimeout(_activeDraftWriteTimer);
    _activeDraftWriteTimer = null;
    const drafts = _readChapterDrafts(chapterId).filter(
      (d) => d.draft_token !== sessionDraftToken && !ownDraftTokens.has(d.draft_token) && !isGone(d)
    );
    drafts.push(...pendingDrafts.filter((d) => ownDraftTokens.has(d.draft_token)).reverse());
    // Máy chủ lưu chữ ở dạng dấu chuẩn: chữ dán vào ở dạng khác, lưu xong vẫn là chữ đã lưu
    if (textarea.value.normalize("NFC") !== currentContent.normalize("NFC")) {
      drafts.push({
        content: textarea.value,
        base_chapter_version_id: currentVersionId ?? null,
        saved_at: new Date().toISOString(),
        draft_token: sessionDraftToken,
      });
    }
    const wasStored = isDraftStored;
    isDraftStored = _writeChapterDrafts(chapterId, drafts);
    if (wasStored && !isDraftStored) {
      const full = _uiGetMessage("sf_draft_full");
      showToast(`${full.title} ${full.body}`, true);
    }
    return isDraftStored;
  };
  const scheduleStoreDrafts = () => {
    if (_activeDraftWriteTimer !== null) clearTimeout(_activeDraftWriteTimer);
    _activeDraftWriteTimer = setTimeout(() => {
      if (!isStaleLoad()) storeDrafts();
    }, 400);
  };

  /** Thẻ khác gõ tiếp thì bản nháp của nó đã mới hơn bản trang này đọc lúc mở; trả về true khi có đổi. */
  const refreshPendingDrafts = () => {
    const stored = new Map(_readChapterDrafts(chapterId).map((d) => [d.draft_token, d]));
    let isChanged = false;
    pendingDrafts = pendingDrafts.map((d) => {
      const now = ownDraftTokens.has(d.draft_token) ? null : stored.get(d.draft_token);
      if (!now || now.content === d.content) return d;
      isChanged = true;
      return now;
    });
    return isChanged;
  };
  _activeEditorStorageHandler = (ev) => {
    if (ev.key !== _getChapterDraftKey(chapterId) || isStaleLoad()) return;
    if (refreshPendingDrafts()) renderSafetyBanners();
  };
  window.addEventListener("storage", _activeEditorStorageHandler);

  setBeforeLeaveGuard(async () => {
    // Hộp đặt xưng hô mở từ lời nhắc của dàn ý
    if (typeof _charMayLeave === "function" && !(await _charMayLeave())) return false;
    if (!(await confirmLeaveOutline())) return false;
    // Rời ô tên là lưu tên, kể cả khi đi bằng nút Lùi (con trỏ còn trong ô): chờ lưu xong rồi mới xét
    if (document.activeElement === titleInput) titleInput.blur();
    await titleQueue;
    if (!cleanTitle(titleInput.value) && getSavedTitle()) keepOldTitle();
    if (isDirty || isTitleDirty()) {
      const isKept = !isDirty || storeDrafts();
      const kParas =
        typeof _uiCountChangedParagraphs === "function"
          ? _uiCountChangedParagraphs(currentContent, textarea.value)
          : 1;
      const fromTime = formatTimeVi(dirtyStartedAt || new Date());
      const titleMsg = _uiGetMessage(isDirty ? "sf_leave_title" : "sf_leave_title_name", { n: chapter.number || "" }).title;
      const bodyMsg = [
        isDirty
          ? _uiGetMessage(isKept ? "sf_leave_body" : "sf_leave_body_full", { k: kParas, time: fromTime, n: chapter.number || "" }).title
          : "",
        isTitleDirty() ? describeBothParts() : "",
      ]
        .filter(Boolean)
        .join(" ");
      const stayLabel =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_leave_stay").title
          : "Ở lại";
      const goLabel =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_leave_go").title
          : "Đi mà không lưu";
      const saveLeaveLabel =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_leave_save").title
          : "Lưu rồi đi";

      if (typeof _uiOpenDialog !== "function") {
        return false;
      }

      return new Promise((resolve) => {
        let settled = false;
        const finish = (val) => {
          if (settled) return;
          settled = true;
          if (!val) {
            _chapterPlace = null;
            if (typeof _liveForgetOrigin === "function") _liveForgetOrigin();
          }
          resolve(val);
        };
        _uiOpenDialog({
          title: titleMsg,
          body: bodyMsg,
          onCancel: () => finish(false),
          actions: [
            {
              label: stayLabel,
              autofocus: true,
              onClick: () => {
                if (typeof _uiCloseDialog === "function") _uiCloseDialog(true);
                finish(false);
              },
            },
            {
              label: goLabel,
              danger: true,
              onClick: () => {
                if (_chapterPlace && _chapterPlace.at !== null) _chapterPlace.at = _chapterPlace.savedAt;
                if (typeof _liveUseSavedPlace === "function") _liveUseSavedPlace();
                const isStored = !isDirty || storeDrafts();
                if (typeof _uiCloseDialog === "function") _uiCloseDialog(false);
                _cleanupEditorListeners();
                // Trình duyệt chỉ giữ bản nháp của chữ, không giữ tên
                if (isDirty && isStored) showToast(_uiGetMessage("sf_left_unsaved", { n: chapter.number || "" }).title);
                finish(true);
              },
            },
            {
              label: saveLeaveLabel,
              primary: true,
              onClick: async (btn) => {
                btn.disabled = true;
                // App đang lưu dở thì chờ xong rồi lưu nốt; bấm Ở lại trong lúc chờ thì thôi, không đi nữa
                while (isSaving) await new Promise((wait) => setTimeout(wait, 100));
                if (settled) return;
                const ok = (!isDirty && !isTitleDirty()) || (await saveAll({ quietSuccessToast: true }));
                if (settled) return;
                if (typeof _uiCloseDialog === "function") _uiCloseDialog(false);
                if (ok) {
                  _cleanupEditorListeners();
                  const savedLeftMsg =
                    typeof _uiGetMessage === "function"
                      ? _uiGetMessage("sf_saved_left", { n: chapter.number || "" }).title
                      : `Đã lưu chương ${chapter.number || ""}.`;
                  showToast(savedLeftMsg);
                  finish(true);
                } else {
                  finish(false);
                }
              },
            },
          ],
        });
      });
    }
    _cleanupEditorListeners();
    return true;
  });

  _activeEditorBeforeUnload = (ev) => {
    // Đóng trang ngay sau khi gõ thì không kịp chờ hẹn giờ ghi bản nháp
    if (isDirty) storeDrafts();
    if (isDirty || isTitleDirty() || hasUnsavedOutline()) {
      ev.preventDefault();
      ev.returnValue = "Có thay đổi chưa lưu. Rời trang?";
      return ev.returnValue;
    }
  };
  window.addEventListener("beforeunload", _activeEditorBeforeUnload);

  const shell = document.createElement("div");
  shell.className = "w-screen";
  // Mục lục, tờ giấy và cột bên; đầu chương và thanh công cụ trải hết bề ngang ở trên
  const grid = document.createElement("div");
  grid.className = "w-grid";

  let paneWidths = _applyWritingPaneWidths(_readWritingPaneWidths());
  const applyAndSavePaneWidths = (nextWidths) => {
    paneWidths = _writeWritingPaneWidths(nextWidths);
    _applyWritingPaneWidths(paneWidths);
  };

  // Helper tạo khối gập một dòng (.srow) trong cột phải "Chương này"
  const createSideCollapsible = (titleText, infoKey, summaryText, bodyNode, moreInfoKeys = []) => {
    const row = document.createElement("div");
    row.className = "srow";
    const headBtn = document.createElement("button");
    headBtn.type = "button";
    headBtn.className = "srow-h";
    headBtn.setAttribute("aria-expanded", "false");
    const chev = _uiCreateIcon("i-chev", "ic ic-sm chev");
    const titleSpan = document.createElement("span");
    titleSpan.className = "srow-t";
    titleSpan.appendChild(document.createTextNode(titleText));
    const xSpan = document.createElement("span");
    xSpan.className = "srow-x";
    xSpan.textContent = summaryText || "";
    const rightSpan = document.createElement("span");
    rightSpan.className = "srow-r";
    headBtn.appendChild(chev);
    headBtn.appendChild(titleSpan);
    headBtn.appendChild(xSpan);
    headBtn.appendChild(rightSpan);
    headBtn.addEventListener("click", () => {
      const open = row.classList.toggle("is-open");
      headBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    const wrapHead = document.createElement("div");
    wrapHead.className = "srow-h-wrap";
    wrapHead.appendChild(headBtn);
    if (infoKey && typeof _uiCreateInfoButton === "function") {
      wrapHead.appendChild(_uiCreateInfoButton(infoKey, titleText, moreInfoKeys));
    }
    const bodyDiv = document.createElement("div");
    bodyDiv.className = "srow-b";
    if (bodyNode) bodyDiv.appendChild(bodyNode);
    row.appendChild(wrapHead);
    row.appendChild(bodyDiv);
    return { row, summaryEl: xSpan, bodyEl: bodyDiv };
  };

  // ==================== CỘT 1: MỤC LỤC (.toc) ====================
  const { chapCol, tocItems, buildTocChapterButton } = _buildChapterToc({
    chapterId,
    mode: "edit",
    getTitle: () => chapter.title,
    bookOverview,
    bookChapters,
    topNode: _createNewChapterButton({
      bookId: chapter.book_id,
      getOverview: () =>
        bookOverview || {
          next_chapter_number: Math.max(0, ...bookChapters.map((c) => Number(c.number))) + 1,
        },
      getActiveRun: () =>
        activeBookRun && {
          chapterNumber:
            activeBookRun.chapter_number || findOverviewChapter(activeBookRun.chapter_id)?.number,
        },
      onBlankCreated: (created) => navigateTo(`#/chapters/${created.id}/edit`),
    }),
  });

  // Khe kéo trái (#g-left) và phải (#g-right)
  const createGutter = (id, label, side) => {
    const g = document.createElement("div");
    g.id = id;
    g.className = "gutter";
    g.setAttribute("role", "separator");
    g.setAttribute("tabindex", "0");
    g.setAttribute("aria-orientation", "vertical");
    g.setAttribute("aria-label", label);
    g.addEventListener("dblclick", () => {
      applyAndSavePaneWidths({ toc: _DEFAULT_TOC_W, side: _DEFAULT_SIDE_W });
    });
    g.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") {
        ev.preventDefault();
        const delta = ev.key === "ArrowRight" ? 16 : -16;
        if (side === "toc") {
          applyAndSavePaneWidths({ toc: paneWidths.toc + delta, side: paneWidths.side });
        } else {
          applyAndSavePaneWidths({ toc: paneWidths.toc, side: paneWidths.side - delta });
        }
      }
    });
    g.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      const startX = ev.clientX;
      const startToc = paneWidths.toc;
      const startSide = paneWidths.side;
      if (typeof g.setPointerCapture === "function") {
        try { g.setPointerCapture(ev.pointerId); } catch (_e) { /* bỏ qua */ }
      }
      const onMove = (moveEv) => {
        const dx = moveEv.clientX - startX;
        if (side === "toc") {
          paneWidths = _applyWritingPaneWidths({ toc: startToc + dx, side: startSide });
        } else {
          paneWidths = _applyWritingPaneWidths({ toc: startToc, side: startSide - dx });
        }
      };
      const onUp = () => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        window.removeEventListener("pointercancel", onUp);
        applyAndSavePaneWidths(paneWidths);
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
      window.addEventListener("pointercancel", onUp);
    });
    return g;
  };
  const gutterLeft = createGutter("g-left", "Kéo đổi bề rộng mục lục", "toc");
  const gutterRight = createGutter("g-right", "Kéo đổi bề rộng bảng phải", "side");

  // ==================== CỘT 2: TRUNG TÂM (.w-main) ====================
  const mainCol = document.createElement("div");
  mainCol.className = "w-main";

  const wordCountSpan = document.createElement("span");
  wordCountSpan.className = "num";
  const saveMarkWrap = _uiRenderSaveMark({
    state: "saved",
    timeText: lastSavedTime ? formatTimeVi(lastSavedTime) : "",
  });

  let getPlaceForReading; // gán khi tờ giấy đã dựng

  const headingText = () =>
    _uiGetMessage("ed_chapter_head", { n: chapter.number, title: chapter.title || "" }).title;
  const pageHeadEl = _uiRenderPageHead({
    crumbs: [
      { label: "Tủ sách", href: "#/shelf", onClick: () => navigateTo("#/shelf") },
      {
        label: (book && book.title) || "Sách",
        href: `#/books/${chapter.book_id}`,
        onClick: () => navigateTo(`#/books/${chapter.book_id}`),
      },
    ],
    title: headingText(),
  });
  // Tên chương là ô sửa được ngay trên tranh; h1 chỉ còn cho trình đọc màn hình
  const headRow = pageHeadEl.querySelector(".head-row");
  const headingEl = pageHeadEl.querySelector("h1");
  headingEl.classList.add("sr");
  const titleInput = document.createElement("textarea");
  titleInput.className = "ch-name";
  titleInput.rows = 1;
  titleInput.spellcheck = false;
  titleInput.setAttribute("aria-label", "Tên chương");
  titleInput.placeholder = placeholderTitle;
  titleInput.value = getSavedTitle();
  headRow.appendChild(titleInput);
  headRow.appendChild(_uiCreateInfoButton("f_ch_title", "Tên chương"));
  const chapterMetaLine = document.createElement("p");
  chapterMetaLine.className = "ch-meta";
  chapterMetaLine.appendChild(document.createTextNode(`Chương ${chapter.number} · `));
  chapterMetaLine.appendChild(wordCountSpan);
  pageHeadEl.appendChild(chapterMetaLine);
  _setChapterLandscape(pageHeadEl, chapter, bookOverview);

  const nextBarHost = document.createElement("div");

  // Thanh công cụ .ed-bar
  const toolbar = document.createElement("div");
  toolbar.className = "ed-bar";

  const tocBtn = document.createElement("button");
  tocBtn.type = "button";
  tocBtn.className = "btn hide-in-focus";
  tocBtn.setAttribute("aria-expanded", "false");
  _setBarButton(tocBtn, "i-menu", "Mục lục");
  const isNarrowScreen = _isNarrowWritingScreen;
  const setTocOpen = _bindTocToggle(tocBtn, grid, chapCol);

  const barTitle = document.createElement("span");
  barTitle.className = "bar-title";
  barTitle.textContent = headingText();

  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "btn";
  saveBtn.textContent = "Lưu";

  const findBtn = document.createElement("button");
  findBtn.type = "button";
  findBtn.className = "btn btn-icon";
  findBtn.setAttribute("aria-pressed", "false");
  _setBarButton(findBtn, "i-search", "Tìm và thay chữ trong chương (Ctrl+F)", true);

  const historyBtn = document.createElement("button");
  historyBtn.type = "button";
  historyBtn.className = "btn btn-sm hidden";
  historyBtn.hidden = true;
  historyBtn.appendChild(_uiCreateIcon("i-history", "ic ic-sm"));
  historyBtn.appendChild(document.createTextNode("Phiên bản"));

  const moreMenuBtn = document.createElement("button");
  moreMenuBtn.type = "button";
  moreMenuBtn.className = "btn btn-icon hide-in-focus";
  moreMenuBtn.setAttribute("aria-label", "Thêm việc với chương");
  moreMenuBtn.setAttribute("aria-haspopup", "menu");
  moreMenuBtn.appendChild(_uiCreateIcon("i-more", "ic"));

  const findingsBtn = document.createElement("button");
  findingsBtn.type = "button";
  findingsBtn.className = "btn hide-in-focus";
  findingsBtn.addEventListener("click", () => {
    navigateTo(`#/chapters/${chapterId}/findings`);
  });
  const checkInfoBtn =
    typeof _uiCreateInfoButton === "function"
      ? _uiCreateInfoButton("w_check", "Kiểm tra")
      : null;
  if (checkInfoBtn) checkInfoBtn.classList.add("hide-in-focus");

  const runChipBtn = document.createElement("button");
  runChipBtn.type = "button";
  runChipBtn.className = "btn run-chip hide-in-focus";
  runChipBtn.setAttribute("aria-expanded", "false");
  _setBarButton(runChipBtn, "i-panel", _uiGetMessage("ed_side_panel").title);

  const focusBtn = document.createElement("button");
  focusBtn.type = "button";
  focusBtn.id = "btn-editor-focus";
  focusBtn.setAttribute("aria-pressed", "false");
  const syncFocusButtonLabel = (isOn) => {
    focusBtn.className = isOn ? "btn" : "btn btn-icon";
    _setBarButton(focusBtn, "i-focus", isOn ? "Thoát viết tập trung" : "Viết tập trung", !isOn);
    focusBtn.setAttribute("aria-pressed", isOn ? "true" : "false");
  };
  const isFocusMode = () => document.getElementById("app-shell")?.getAttribute("data-focus") === "on";
  // Sang chương khác thì vẫn đang viết tập trung
  syncFocusButtonLabel(isFocusMode());
  const setFocusMode = (isOn) => {
    const appShell = document.getElementById("app-shell");
    if (!appShell || isStaleLoad()) return;
    if (isOn) appShell.setAttribute("data-focus", "on");
    else appShell.removeAttribute("data-focus");
    shell.classList.remove("is-typing");
    syncFocusButtonLabel(isOn);
  };
  let sinking = null;
  focusBtn.addEventListener("click", () => {
    // Bấm lần nữa lúc tranh còn đang chìm là thôi không vào
    if (sinking) {
      sinking.cancel();
      sinking = null;
      return;
    }
    sinking = isFocusMode() ? null : _sinkPicture(pageHeadEl, () => {
      sinking = null;
      setFocusMode(true);
    });
    if (!sinking) setFocusMode(!isFocusMode());
  });
  // Đang gõ trong chế độ tập trung thì thanh công cụ lùi đi, rê chuột là hiện lại
  shell.addEventListener("pointermove", (e) => {
    if (e.movementX || e.movementY) shell.classList.remove("is-typing");
  });

  const barSpacer = document.createElement("span");
  barSpacer.className = "spacer";

  const askAiBtn = _uiRenderAskAi(() => getAskAiItems());
  askAiBtn.classList.add("ask-ai", "hide-in-focus");
  askAiBtn.title = _uiGetMessage("ask_ai_chapter", { n: chapter.number }).title;

  toolbar.appendChild(tocBtn);
  toolbar.appendChild(_buildWriteReadSwitch(chapterId, "edit", () => getPlaceForReading()));
  toolbar.appendChild(barTitle);
  toolbar.appendChild(barSpacer);
  toolbar.appendChild(saveMarkWrap);
  toolbar.appendChild(saveBtn);
  toolbar.appendChild(askAiBtn);
  toolbar.appendChild(findingsBtn);
  if (checkInfoBtn) toolbar.appendChild(checkInfoBtn);
  toolbar.appendChild(runChipBtn);
  toolbar.appendChild(findBtn);
  toolbar.appendChild(focusBtn);
  toolbar.appendChild(moreMenuBtn);

  _showBarTitleWhenGone(toolbar, titleInput);

  const workspace = document.createElement("div");
  workspace.className = "editor-workspace w-paper-wrap";

  const bannerHost = document.createElement("div");
  bannerHost.className = "editor-safety-banners";
  bannerHost.hidden = true;

  const findbarHost = document.createElement("div");
  findbarHost.id = "findbar-host";

  const textareaWrap = document.createElement("div");
  textareaWrap.className = "editor-textarea-wrap paper-wrap";

  const draftMirror = document.createElement("div");
  draftMirror.className = "editor-draft-mirror hidden";
  draftMirror.setAttribute("aria-hidden", "true");
  draftMirror.hidden = true;

  const paperArticle = document.createElement("article");
  paperArticle.className = "paper";
  paperArticle.id = "paper";

  const paperMarks = document.createElement("div");
  paperMarks.className = "paper-marks";
  paperArticle.appendChild(paperMarks);

  const parasHost = document.createElement("div");
  parasHost.id = "paras";
  paperArticle.appendChild(parasHost);

  // Chương chưa có chữ: núi nét phác ở cuối tờ giấy, có chữ đầu tiên thì tan đi
  let blankSketch = null;
  const syncBlankSketch = () => {
    const isBlank = paperDoc.paras.length === 1 && !paperDoc.paras[0];
    if (isBlank && !blankSketch) {
      blankSketch = _uiBuildSketch("mountain");
      blankSketch.classList.add("paper-sketch");
      paperArticle.appendChild(blankSketch);
    }
    paperArticle.classList.toggle("is-blank", isBlank);
  };

  const paperDoc = _splitPaperDocument(currentContent);
  let paperReadOnly = false;
  const dirtyParaIndices = new Set();
  const findState = { open: false, query: "", replace: "", cur: 0 };
  let sideCtx = "chuong"; // "luot" | "chuong" | "chon" | "kiem" | "suavan"
  let selectedText = "";
  let selectedParaNum = 1;
  let activeIssueId = null;
  let avoidDraftAlt = "";
  // Đoạn đang mở đoạn cũ, ghi theo dấu nhận diện để thêm hay bớt đoạn phía trên không làm lệch
  const shownOldKeys = new Set();
  const undoStack = [];
  const redoStack = [];
  let pendingFollowupSave = false;

  // Giữ dấu nhận diện riêng cho từng đoạn, kể cả khi hai đoạn trùng chữ.
  let paraKeys = paperDoc.paras.map(() => ({}));
  let savedKeys = paraKeys.slice();
  let savedDoc = _splitPaperDocument(currentContent);
  // Máy chủ lưu chữ có dấu ở dạng chuẩn (NFC); chữ dán vào có thể ở dạng rời, so thẳng thì tưởng là chưa lưu
  const _getPaperValue = () => _joinPaperDocument(paperDoc).normalize("NFC");
  const paperInk = _createPaperInk(parasHost, {
    indexOfKey: (key) => paraKeys.indexOf(key),
    listUnsaved: () => {
      if (dirtyParaIndices.size === 0) return [];
      const saved = new Map(savedKeys.map((key, i) => [key, savedDoc.paras[i]]));
      // Tách, ghép hay chuyển đoạn thì chữ vẫn là chữ đã lưu
      const isMoved = (text) => text.trim().length > 12 && currentContent.includes(text.trim());
      return Array.from(dirtyParaIndices)
        .filter((i) => paraKeys[i])
        .map((i) => ({ key: paraKeys[i], before: saved.get(paraKeys[i]) || "", after: paperDoc.paras[i], isMoved }));
    },
  });
  // Viết tập trung: hai đoạn kề đoạn đang viết lùi ít hơn. Không dùng :has() vì mỗi phím gõ chậm thêm hơn 1 ms
  parasHost.addEventListener("focusin", (e) => {
    const row = e.target.closest(".para");
    for (const other of parasHost.querySelectorAll(".is-beside")) other.classList.remove("is-beside");
    for (const near of [row?.previousElementSibling, row?.nextElementSibling]) near?.classList.add("is-beside");
  });
  // Chỗ máy thấy đã hiện rồi thì không vẽ lại vòng khoanh
  let seenFindings = null;
  const _signFinding = (f) => [f.error_code, f.sentence || f.excerpt].join("|");
  const _snapshot = (index, offset) => ({
    doc: { ...paperDoc, paras: paperDoc.paras.slice(), seps: paperDoc.seps.slice() },
    keys: paraKeys.slice(), index, offset,
  });

  const _syncDirtyParas = () => {
    dirtyParaIndices.clear();
    const saved = new Map(savedKeys.map((key, i) => [key, savedDoc.paras[i]]));
    paraKeys.forEach((key, i) => {
      if (saved.get(key) !== paperDoc.paras[i].normalize("NFC")) dirtyParaIndices.add(i);
    });
  };

  const _setPaperValue = (val) => {
    const next = typeof val === "string" ? val : "";
    Object.assign(paperDoc, _splitPaperDocument(next));
    savedDoc = _splitPaperDocument(currentContent);
    savedKeys = savedDoc.paras.map((_, i) => savedKeys[i] || {});
    paraKeys = paperDoc.paras.map((_, i) => savedKeys[i] || {});
    _syncDirtyParas();
    _renderPaperParagraphs();
  };

  const _restoreEdit = (from, to) => {
    const { state, index, offset, draftSwap } = from.pop();
    to.push({ state: _snapshot(index, offset), index: state.index, offset: state.offset, draftSwap });
    if (draftSwap) {
      // Bước "dùng bản nháp": lùi thì bản nháp chờ lại và chữ gõ trước đó lên giấy, làm lại thì ngược lại
      const [back, taken] =
        from === undoStack ? [draftSwap.used, draftSwap.typed] : [draftSwap.typed, draftSwap.used];
      pendingDrafts = pendingDrafts.filter((d) => d !== taken && d !== back);
      if (back && back.content !== currentContent && !savedContents.has(back.content)) pendingDrafts.unshift(back);
    }
    Object.assign(paperDoc, state.doc);
    paraKeys = state.keys;
    _syncDirtyParas();
    _notifyPaperEdited();
    if (draftSwap) {
      storeDrafts();
      renderSafetyBanners();
    }
    _renderPaperParagraphs(state.index, state.offset);
  };

  const textarea = {
    get value() {
      return _getPaperValue();
    },
    set value(v) {
      _setPaperValue(v);
    },
    get readOnly() {
      return paperReadOnly;
    },
    set readOnly(flag) {
      paperReadOnly = Boolean(flag);
      parasHost.querySelectorAll("p.para-p").forEach((el) => {
        el.setAttribute("contenteditable", paperReadOnly ? "false" : "true");
      });
    },
    scrollTop: 0,
    scrollLeft: 0,
    addEventListener(type, fn) {
      paperArticle.addEventListener(type, fn);
    },
    dispatchEvent(ev) {
      paperArticle.dispatchEvent(ev);
    },
  };

  textareaWrap.appendChild(paperArticle);
  textareaWrap.appendChild(draftMirror);

  _editorState = {
    container,
    chapterId,
    chapterNumber: chapter.number,
    textareaWrap,
    textarea,
    paperArticle,
    parasHost,
    getIsDirty: () => isDirty || isTitleDirty(),
  };
  if (typeof globalThis !== "undefined") globalThis._editorState = _editorState;

  const drawerScrim = document.createElement("div");
  drawerScrim.className = "editor-drawer-scrim hidden";
  drawerScrim.setAttribute("aria-hidden", "true");

  const historyDrawer = document.createElement("aside");
  historyDrawer.className = "history-drawer hidden";
  historyDrawer.setAttribute("aria-label", "Lịch sử phiên bản");

  const contextPackDrawer = document.createElement("aside");
  contextPackDrawer.className = "context-pack-drawer hidden";
  contextPackDrawer.setAttribute("aria-label", "AI sẽ nhận gì");

  workspace.appendChild(textareaWrap);

  // Thanh công cụ và hàng tìm chữ cùng dính ở đỉnh khi cuộn
  const stickyTop = document.createElement("div");
  stickyTop.className = "ed-top";
  stickyTop.appendChild(toolbar);
  stickyTop.appendChild(findbarHost);

  mainCol.appendChild(bannerHost);
  mainCol.appendChild(workspace);

  // ==================== CỘT 3: BẢNG PHẢI (.side) ====================
  const aiPanel = document.createElement("aside");
  aiPanel.className = "side";
  aiPanel.setAttribute("aria-label", "Lượt viết và chương này");

  const sideHead = document.createElement("div");
  sideHead.className = "side-h";
  const sideTabs = document.createElement("div");
  sideTabs.className = "side-tabs";
  const sideTabButtons = [
    ["luot", "Lượt viết"],
    ["chuong", "Chương này"],
  ].map(([ctx, label]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.dataset.ctx = ctx;
    btn.textContent = label;
    btn.addEventListener("click", () => _switchSideContext(ctx));
    sideTabs.appendChild(btn);
    return btn;
  });
  const sideTitle = document.createElement("h2");
  sideTitle.className = "side-title";
  const aiCloseBtn = document.createElement("button");
  aiCloseBtn.type = "button";
  aiCloseBtn.className = "btn btn-sm btn-icon btn-quiet";
  aiCloseBtn.setAttribute("aria-label", "Đóng cột bên");
  aiCloseBtn.appendChild(_uiCreateIcon("i-x", "ic ic-sm"));
  sideHead.replaceChildren(sideTabs, sideTitle, aiCloseBtn);
  aiPanel.appendChild(sideHead);

  const runBox = document.createElement("div");
  runBox.className = "run-box";
  runBox.setAttribute("aria-label", "Lượt viết");
  // Ô lượt viết tự hiện mỗi lần vẽ lại, nên cột bên ẩn hiện nó qua lớp ngoài
  const runSec = document.createElement("section");
  runSec.appendChild(runBox);
  aiPanel.appendChild(runSec);

  const outlineBox = document.createElement("section");
  outlineBox.className = "editor-ai-card outline-review hidden";
  outlineBox.hidden = true;
  outlineBox.setAttribute("aria-label", "Duyệt dàn ý");
  aiPanel.appendChild(outlineBox);

  // Khối "Chương này" — các mục gập một dòng (mặc định đóng)
  const chapterMetaSec = document.createElement("section");
  chapterMetaSec.className = "side-sec";
  const srowsWrap = document.createElement("div");
  srowsWrap.className = "srows";
  chapterMetaSec.appendChild(srowsWrap);

  const ctxCard = document.createElement("div");
  ctxCard.className = "editor-context-card";

  const ctxForm = document.createElement("form");
  ctxForm.className = "editor-context-form";
  ctxForm.autocomplete = "off";
  ctxForm.noValidate = true;

  const storyDaysGroup = document.createElement("div");
  storyDaysGroup.className = "form-field";

  const storyDaysRow = document.createElement("div");
  storyDaysRow.className = "editor-story-days-row";

  const dayStartField = document.createElement("div");
  dayStartField.className = "form-field";

  const dayStartLabelRow = document.createElement("div");
  dayStartLabelRow.className = "f-label";
  const dayStartLabel = document.createElement("label");
  dayStartLabel.setAttribute("for", "editor-ctx-story-day-start");
  dayStartLabel.textContent = "Ngày truyện bắt đầu";
  dayStartLabelRow.appendChild(dayStartLabel);

  const dayStartInput = document.createElement("input");
  dayStartInput.type = "number";
  dayStartInput.id = "editor-ctx-story-day-start";
  dayStartInput.className = "input";
  dayStartInput.min = "1";
  dayStartInput.step = "1";
  dayStartInput.value =
    chapter.story_day_start !== null && chapter.story_day_start !== undefined
      ? String(chapter.story_day_start)
      : "";

  dayStartField.appendChild(dayStartLabelRow);
  dayStartField.appendChild(dayStartInput);

  const dayEndField = document.createElement("div");
  dayEndField.className = "form-field";

  const dayEndLabelRow = document.createElement("div");
  dayEndLabelRow.className = "f-label";
  const dayEndLabel = document.createElement("label");
  dayEndLabel.setAttribute("for", "editor-ctx-story-day-end");
  dayEndLabel.textContent = "Ngày truyện kết thúc";
  dayEndLabelRow.appendChild(dayEndLabel);

  const dayEndInput = document.createElement("input");
  dayEndInput.type = "number";
  dayEndInput.id = "editor-ctx-story-day-end";
  dayEndInput.className = "input";
  dayEndInput.min = "1";
  dayEndInput.step = "1";
  dayEndInput.value =
    chapter.story_day_end !== null && chapter.story_day_end !== undefined
      ? String(chapter.story_day_end)
      : "";

  dayEndField.appendChild(dayEndLabelRow);
  dayEndField.appendChild(dayEndInput);

  storyDaysRow.appendChild(dayStartField);
  storyDaysRow.appendChild(dayEndField);

  const storyDaysHint = document.createElement("div");
  storyDaysHint.className = "form-hint";
  storyDaysHint.textContent =
    "Ngày 1 = ngày mở đầu truyện. Chương trong một ngày: hai ô cùng số. Để trống nếu chưa biết.";

  storyDaysGroup.appendChild(storyDaysRow);
  storyDaysGroup.appendChild(storyDaysHint);
  ctxForm.appendChild(storyDaysGroup);

  const locField = document.createElement("div");
  locField.className = "form-field";

  const locLabelRow = document.createElement("div");
  locLabelRow.className = "f-label";
  const locLabel = document.createElement("label");
  locLabel.setAttribute("for", "editor-ctx-location");
  locLabel.textContent = "Nơi chốn";
  locLabelRow.appendChild(locLabel);

  const locInput = document.createElement("input");
  locInput.type = "text";
  locInput.id = "editor-ctx-location";
  locInput.className = "input";
  locInput.maxLength = 200;
  locInput.setAttribute("spellcheck", "false");
  locInput.value = chapterContext.location || "";

  locField.appendChild(locLabelRow);
  locField.appendChild(locInput);
  ctxForm.appendChild(locField);

  const toneField = document.createElement("div");
  toneField.className = "form-field";

  const toneLabelRow = document.createElement("div");
  toneLabelRow.className = "f-label";
  const toneLabel = document.createElement("label");
  toneLabel.setAttribute("for", "editor-ctx-tone");
  toneLabel.textContent = "Không khí";
  toneLabelRow.appendChild(toneLabel);

  const toneSelect = document.createElement("select");
  toneSelect.id = "editor-ctx-tone";
  toneSelect.className = "input";

  const emptyToneOpt = document.createElement("option");
  emptyToneOpt.value = "";
  emptyToneOpt.textContent = "Chưa chọn";
  if (!chapterContext.tone) {
    emptyToneOpt.selected = true;
  }
  toneSelect.appendChild(emptyToneOpt);

  for (const item of WORLD_CHAPTER_TONE_OPTIONS) {
    const opt = document.createElement("option");
    opt.value = item.value;
    opt.textContent = item.label;
    if (item.value === chapterContext.tone) {
      opt.selected = true;
    }
    toneSelect.appendChild(opt);
  }

  toneField.appendChild(toneLabelRow);
  toneField.appendChild(toneSelect);
  ctxForm.appendChild(toneField);

  const layerField = document.createElement("div");
  layerField.className = "form-field";

  const layerLabelRow = document.createElement("div");
  layerLabelRow.className = "f-label";
  const layerLabel = document.createElement("label");
  layerLabel.setAttribute("for", "editor-ctx-story-layer");
  layerLabel.textContent = "Tầng truyện";
  layerLabelRow.appendChild(layerLabel);

  const layerSelect = document.createElement("select");
  layerSelect.id = "editor-ctx-story-layer";
  layerSelect.className = "input";

  const curLayer = chapterContext.story_layer || "main";
  for (const item of WORLD_STORY_LAYER_OPTIONS) {
    const opt = document.createElement("option");
    opt.value = item.value;
    opt.textContent = item.label;
    if (item.value === curLayer) {
      opt.selected = true;
    }
    layerSelect.appendChild(opt);
  }

  layerField.appendChild(layerLabelRow);
  layerField.appendChild(layerSelect);
  ctxForm.appendChild(layerField);

  const presentFieldset = document.createElement("fieldset");
  presentFieldset.className = "editor-present-fieldset";

  const presentLegend = document.createElement("legend");
  presentLegend.className = "f-label editor-present-legend";
  presentLegend.appendChild(document.createTextNode("Có mặt"));
  presentFieldset.appendChild(presentLegend);

  const activeBookChars = bookCharacters.filter((c) => c.deleted === 0);
  const deletedBookChars = bookCharacters.filter((c) => c.deleted === 1);
  const storedPresentIds = Array.isArray(chapterContext.present_character_ids)
    ? chapterContext.present_character_ids
    : [];
  const storedPresentSet = new Set(storedPresentIds);

  const presentCheckboxes = [];

  for (const ch of activeBookChars) {
    const chkRow = document.createElement("div");
    chkRow.className = "editor-present-item";

    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.id = `editor-ctx-char-${ch.id}`;
    chk.dataset.characterId = String(ch.id);
    chk.checked = storedPresentSet.has(ch.id);

    const lbl = document.createElement("label");
    lbl.className = "editor-present-label";
    lbl.setAttribute("for", chk.id);
    lbl.textContent = ch.name;

    chkRow.appendChild(chk);
    chkRow.appendChild(lbl);
    presentFieldset.appendChild(chkRow);
    presentCheckboxes.push(chk);
  }

  for (const savedId of storedPresentIds) {
    const trashedMatch = deletedBookChars.find((c) => c.id === savedId);
    if (trashedMatch) {
      const chkRow = document.createElement("div");
      chkRow.className = "editor-present-item is-trashed";

      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.id = `editor-ctx-char-${trashedMatch.id}`;
      chk.dataset.characterId = String(trashedMatch.id);
      chk.checked = true;
      chk.disabled = true;

      const lbl = document.createElement("label");
      lbl.className = "editor-present-label";
      lbl.setAttribute("for", chk.id);
      lbl.textContent = `${trashedMatch.name} (đang ở mục Đã xóa)`;

      chkRow.appendChild(chk);
      chkRow.appendChild(lbl);
      presentFieldset.appendChild(chkRow);
      presentCheckboxes.push(chk);
    }
  }

  if (activeBookChars.length === 0) {
    const noCharNote = document.createElement("p");
    noCharNote.className = "editor-context-muted";
    noCharNote.textContent = "Thêm nhân vật ở trang Nhân vật.";
    presentFieldset.appendChild(noCharNote);
  }

  ctxForm.appendChild(presentFieldset);

  const ctxActions = document.createElement("div");
  ctxActions.className = "section-actions";

  const saveCtxBtn = document.createElement("button");
  saveCtxBtn.type = "submit";
  saveCtxBtn.className = "btn";
  saveCtxBtn.textContent = "Lưu bối cảnh";

  const ctxStatusSpan = document.createElement("span");
  ctxStatusSpan.className = "settings-status hidden";

  ctxActions.appendChild(saveCtxBtn);
  ctxActions.appendChild(ctxStatusSpan);
  ctxForm.appendChild(ctxActions);

  ctxForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    saveCtxBtn.disabled = true;
    ctxStatusSpan.className = "settings-status hidden";
    ctxStatusSpan.textContent = "";

    const selectedIds = [];
    for (const chk of presentCheckboxes) {
      if (chk.checked) {
        const parsedId = parseInt(chk.dataset.characterId, 10);
        if (!Number.isNaN(parsedId) && parsedId > 0) {
          selectedIds.push(parsedId);
        }
      }
    }

    const parseStoryDayVal = (raw) => {
      const trimmed = String(raw ?? "").trim();
      if (trimmed === "") return null;
      if (/^-?\d+$/.test(trimmed)) return parseInt(trimmed, 10);
      return trimmed;
    };

    try {
      const savedCtx = await callApi(
        `/api/chapters/${chapterId}/chapter_context`,
        {
          method: "PUT",
          body: {
            location: locInput.value,
            present_character_ids: selectedIds,
            tone: toneSelect.value || null,
            story_layer: layerSelect.value,
          },
          silentError: true,
        }
      );
      chapterContext = savedCtx;
      locInput.value = savedCtx.location || "";

      const savedChap = await callApi(
        `/api/chapters/${chapterId}/story_days`,
        {
          method: "PUT",
          body: {
            story_day_start: parseStoryDayVal(dayStartInput.value),
            story_day_end: parseStoryDayVal(dayEndInput.value),
          },
          silentError: true,
        }
      );
      chapter.story_day_start = savedChap.story_day_start;
      chapter.story_day_end = savedChap.story_day_end;
      dayStartInput.value =
        savedChap.story_day_start !== null &&
        savedChap.story_day_start !== undefined
          ? String(savedChap.story_day_start)
          : "";
      dayEndInput.value =
        savedChap.story_day_end !== null &&
        savedChap.story_day_end !== undefined
          ? String(savedChap.story_day_end)
          : "";

      ctxStatusSpan.className = "settings-status status-saved";
      ctxStatusSpan.textContent = "Đã lưu";
      showToast("Đã lưu bối cảnh của chương.");
    } catch (err) {
      const detail =
        typeof _uiGetUserErrorText === "function"
          ? _uiGetUserErrorText(err, "er_unknown")
          : (err && (err.detail || err.message)) ||
            "Việc vừa rồi chưa xong vì một lỗi app không lường trước.";
      ctxStatusSpan.className = "settings-status form-error";
      ctxStatusSpan.textContent = detail;
    } finally {
      saveCtxBtn.disabled = false;
    }
  });

  ctxCard.appendChild(ctxForm);
  const ctxSummaryText = [
    chapter.story_day_start != null
      ? chapter.story_day_end != null && chapter.story_day_end !== chapter.story_day_start
        ? `Ngày ${chapter.story_day_start}–${chapter.story_day_end}`
        : `Ngày ${chapter.story_day_start}`
      : "",
    chapterContext.location || "",
  ]
    .filter(Boolean)
    .join(" · ");
  const ctxCollapsible = createSideCollapsible(
    "Bối cảnh của chương",
    "ed_ctx",
    ctxSummaryText || "Chưa ghi",
    ctxCard,
    ["ed_day_start", "ed_day_end", "ed_place", "ed_mood", "ed_layer", "ed_cast"]
  );
  srowsWrap.appendChild(ctxCollapsible.row);

  // Khối "Sổ truyện của chương" (gập một dòng)
  const chronBody = document.createElement("div");
  chronBody.className = "dlg-stack";
  const chronTextEl = document.createElement("p");
  chronTextEl.className = "small";
  chronBody.appendChild(chronTextEl);
  const chronSaveBtn = document.createElement("button");
  chronSaveBtn.type = "button";
  chronSaveBtn.className = "btn btn-sm";
  chronSaveBtn.textContent = "Lưu lại biên niên";
  const chronLockNote = document.createElement("span");
  chronLockNote.className = "locked-why hidden";
  chronBody.appendChild(chronSaveBtn);
  chronBody.appendChild(chronLockNote);
  const chronCollapsible = createSideCollapsible(
    "Sổ truyện của chương",
    "ed_chron",
    chapter.summarized_chapter_version_id ? "Đã ghi" : "Chưa ghi",
    chronBody
  );
  srowsWrap.appendChild(chronCollapsible.row);

  // Khối "Dàn ý đã duyệt" (ẩn C-<id> bằng tên nhân vật thật)
  if (approvedPlan && approvedPlan.outline_json) {
    let parsedOutline = approvedPlan.outline_json;
    if (typeof parsedOutline === "string") {
      try { parsedOutline = JSON.parse(parsedOutline); } catch (_e) { parsedOutline = null; }
    }
    if (parsedOutline && typeof parsedOutline === "object") {
      const olBody = document.createElement("div");
      olBody.className = "dlg-stack";
      if (parsedOutline.goal) {
        const gp = document.createElement("p");
        gp.className = "small";
        gp.textContent = _replaceCharacterIdsWithNames(parsedOutline.goal, bookCharacters);
        olBody.appendChild(gp);
      }
      if (Array.isArray(parsedOutline.scenes) && parsedOutline.scenes.length > 0) {
        const olList = document.createElement("ol");
        olList.className = "dlg-list";
        for (const sc of parsedOutline.scenes) {
          const li = document.createElement("li");
          const scText = (sc && (sc.purpose || sc.goal || sc.summary || sc.title)) || "";
          li.textContent = _replaceCharacterIdsWithNames(scText, bookCharacters);
          olList.appendChild(li);
        }
        olBody.appendChild(olList);
      }
      const olSummary =
        Array.isArray(parsedOutline.scenes) && parsedOutline.scenes.length > 0
          ? `${parsedOutline.scenes.length} cảnh`
          : "Đã duyệt";
      const olCollapsible = createSideCollapsible(
        "Dàn ý đã duyệt",
        "ol_goal",
        olSummary,
        olBody
      );
      srowsWrap.appendChild(olCollapsible.row);
    }
  }

  // Khối "Danh sách tránh của sách"
  const avoidBody = document.createElement("div");
  avoidBody.className = "dlg-stack";
  const avoidCollapsible = createSideCollapsible(
    "Danh sách tránh của sách",
    "ed_avoid",
    `${avoidPairs.length} / 12`,
    avoidBody
  );
  srowsWrap.appendChild(avoidCollapsible.row);

  // Thẻ "AI sẽ nhận gì" (gập một dòng, giữ nguyên 5 nhãn bước)
  const cpCard = document.createElement("div");
  cpCard.className = "editor-context-pack-card";

  const cpDesc = document.createElement("p");
  cpDesc.className = "editor-ai-card-desc";
  cpDesc.textContent =
    "Xem nguyên văn những gì AI sẽ nhận cho chương này, phần nào bao nhiêu ký tự, phần nào bị cắt.";
  cpCard.appendChild(cpDesc);

  const cpRoleField = document.createElement("div");
  cpRoleField.className = "form-field";

  const cpRoleLabelRow = document.createElement("div");
  cpRoleLabelRow.className = "f-label";
  const cpRoleLabel = document.createElement("label");
  cpRoleLabel.setAttribute("for", "editor-context-pack-role");
  cpRoleLabel.textContent = "Bước";
  cpRoleLabelRow.appendChild(cpRoleLabel);

  const cpRoleSelect = document.createElement("select");
  cpRoleSelect.id = "editor-context-pack-role";
  cpRoleSelect.className = "select";

  const roleChoices = [
    { value: "outline", label: "Bước dàn ý" },
    { value: "brief", label: "Bước chuẩn bị" },
    { value: "draft", label: "Bước viết", selected: true },
    { value: "summarize", label: "Bước biên niên" },
    { value: "update_state", label: "Bước cập nhật sổ" },
  ];
  for (const choice of roleChoices) {
    const opt = document.createElement("option");
    opt.value = choice.value;
    opt.textContent = choice.label;
    if (choice.selected) opt.selected = true;
    cpRoleSelect.appendChild(opt);
  }
  cpRoleField.appendChild(cpRoleLabelRow);
  cpRoleField.appendChild(cpRoleSelect);
  cpCard.appendChild(cpRoleField);

  const cpOpenBtn = document.createElement("button");
  cpOpenBtn.type = "button";
  cpOpenBtn.className = "btn btn-sm";
  cpOpenBtn.textContent = "Xem AI sẽ nhận gì";
  cpCard.appendChild(cpOpenBtn);

  const cpCollapsible = createSideCollapsible(
    "AI sẽ nhận gì",
    "ed_pack",
    "Xem theo từng bước",
    cpCard,
    ["ed_pack_step"]
  );
  srowsWrap.appendChild(cpCollapsible.row);

  const sideCtxSec = document.createElement("section");
  sideCtxSec.className = "side-ctx-body hidden";
  sideCtxSec.hidden = true;
  aiPanel.appendChild(sideCtxSec);
  aiPanel.appendChild(chapterMetaSec);

  // Màn rộng: cột bên là một cột cạnh tờ giấy; màn hẹp: ngăn kéo có lớp phủ
  const setSideOpen = (open) => {
    sideOpen = Boolean(open);
    const asDrawer = sideOpen && isNarrowScreen();
    grid.classList.toggle("has-side", sideOpen && !asDrawer);
    aiPanel.classList.toggle("is-open", asDrawer);
    runChipBtn.setAttribute("aria-expanded", sideOpen ? "true" : "false");
    _uiSyncScrim();
  };
  const closeSide = () => {
    setSideOpen(false);
    if (sideCtx !== "luot" && sideCtx !== "chuong") _showSideContext("chuong");
    runChipBtn.focus({ preventScroll: true });
  };
  const getUnfinishedRun = () =>
    activeChapterRun && activeChapterRun.status !== "done" ? activeChapterRun : null;
  runChipBtn.addEventListener("click", () => {
    if (sideOpen) closeSide();
    else _switchSideContext(getUnfinishedRun() ? "luot" : "chuong");
  });
  aiCloseBtn.addEventListener("click", closeSide);
  aiPanel.onPaneClosed = closeSide;

  // Cột bên tự mở một lần mỗi khi lượt viết của chương này chạy, lỗi hoặc dừng; tác giả đóng thì đợi lượt đổi trạng thái
  let autoSideKey = livePlace ? livePlace.autoSideKey : "";
  const openSideForRun = (run) => {
    const info = run ? _resolveWritingRunStepInfo(run) : {};
    const state = info.isRunning ? "chạy" : info.isStopped ? "dừng" : info.isError ? "lỗi" : "";
    const key = state && `${run.id}:${state}`;
    if (key === autoSideKey) return;
    autoSideKey = key;
    if (key && !isNarrowScreen() && !sideOpen) {
      _showSideContext("luot");
      setSideOpen(true);
    }
  };

  grid.appendChild(chapCol);
  grid.appendChild(gutterLeft);
  grid.appendChild(mainCol);
  grid.appendChild(gutterRight);
  grid.appendChild(aiPanel);
  shell.appendChild(pageHeadEl);
  shell.appendChild(nextBarHost);
  shell.appendChild(stickyTop);
  shell.appendChild(grid);
  shell.appendChild(drawerScrim);
  shell.appendChild(historyDrawer);
  shell.appendChild(contextPackDrawer);
  const outlineScreen = document.createElement("div");
  outlineScreen.className = "outline-screen hidden";
  outlineScreen.hidden = true;
  outlineScreen.setAttribute("aria-label", "Duyệt dàn ý");
  container.replaceChildren();
  container.appendChild(shell);
  container.appendChild(outlineScreen);

  let needsResave = Boolean(chapter.needs_resave);
  let isSummarizing = false;

  const findOverviewChapter = (id) => {
    if (!bookOverview || !Array.isArray(bookOverview.chapters)) return null;
    return bookOverview.chapters.find((c) => Number(c.id) === Number(id)) || null;
  };
  let curOverviewChap = findOverviewChapter(chapterId);
  let activeBookRun = _pickBookActiveWritingRun(bookOverview)?.run || null;
  const findLatestWrittenChap = () => {
    const src =
      bookOverview && Array.isArray(bookOverview.chapters)
        ? bookOverview.chapters
        : bookChapters;
    const written = src
      .filter((c) => Number(c.word_count || 0) > 0 || c.has_text)
      .sort((a, b) => Number(b.number || 0) - Number(a.number || 0));
    return written.length > 0 ? written[0] : null;
  };
  let latestWrittenChap = findLatestWrittenChap();

  // Sổ truyện so với chữ hiện tại: "behind" chưa ghi theo chữ này, "bundle" gói còn chờ duyệt, "" đã ghi
  const getLedgerState = () => {
    if (needsResave || chapter.ledger_undone_pending || !chapter.summarized_chapter_version_id) {
      return "behind";
    }
    return curOverviewChap && curOverviewChap.has_pending_bundle ? "bundle" : "";
  };
  const getRunBoxKey = () =>
    `${getLedgerState()}:${curOverviewChap ? Number(curOverviewChap.work_count || 0) : 0}`;
  let shownRunBoxKey = getRunBoxKey();
  // Mỗi lần hỏi máy chủ, và mỗi lần chữ trên trang đổi sang bản khác, lấy một số thứ tự
  let reloadSeq = 1;
  let appliedSeq = 1;
  let overviewWantedSeq = 1;
  let overviewReadSeq = bookOverview ? 1 : 0;

  // Trang chuyển sang bản `ver` (vừa lưu, vừa mở, vừa khôi phục): mọi câu trả lời đang chờ đều đã cũ
  const setOpenVersion = (ver) => {
    reloadSeq += 1;
    appliedSeq = reloadSeq;
    overviewWantedSeq = reloadSeq;
    currentContent = ver.content || "";
    currentVersionId = ver.id;
    lastSavedTime = ver.created_at;
    currentVersionSource = ver.source;
    // Tính như máy chủ (_chapter_row_to_dict), tới khi đọc lại xong
    needsResave = Boolean(
      chapter.summarized_chapter_version_id &&
        currentVersionId !== chapter.summarized_chapter_version_id
    );
    saveErrorState = false;
    conflictState = null;
    newVersionState = null;
  };

  // Hàm duy nhất tải lại thông tin của chương: đọc xong hết rồi mới cập nhật mọi nơi.
  // withOverview = false: chỉ đọc Tổng quan khi sổ của chương đổi, hoặc lần đọc trước chưa xong.
  const reloadChapterInfo = async (withOverview = true) => {
    if (isStaleLoad()) return;
    reloadSeq += 1;
    const seq = reloadSeq;
    if (withOverview) overviewWantedSeq = seq;
    // Đang lưu thì bỏ, vì lưu xong sẽ hỏi lại
    const isLate = () => isStaleLoad() || isSaving || seq < appliedSeq;
    let fresh;
    let offered = newVersionState;
    let freshOverview = null;
    try {
      fresh = await callApi(`/api/chapters/${chapterId}`, { silentError: true });
      if (isLate()) return;
      const latestId = fresh.current_chapter_version_id ?? null;
      if (latestId === null || latestId === currentVersionId) {
        offered = null;
      } else if (!conflictState && (!offered || offered.serverVer.id !== latestId)) {
        const serverVer = await callApi(
          `/api/chapters/${chapterId}/chapter_versions/${latestId}`,
          { silentError: true }
        );
        offered = { serverVer };
      }
      if (
        overviewReadSeq < overviewWantedSeq ||
        fresh.summarized_chapter_version_id !== chapter.summarized_chapter_version_id ||
        Boolean(fresh.ledger_undone_pending) !== Boolean(chapter.ledger_undone_pending)
      ) {
        freshOverview = await callApi(`/api/books/${chapter.book_id}/overview`, { silentError: true });
      }
    } catch (_e) {
      // Giữ nguyên thông tin cũ; các số thứ tự chưa đổi nên lần hỏi sau đọc lại đủ
      return;
    }
    if (isLate()) return;
    appliedSeq = seq;
    const bannerChanged = offered?.serverVer.id !== newVersionState?.serverVer.id;
    const ledgerChanged = Boolean(fresh.needs_resave) !== needsResave;
    const titleChanged = fresh.title !== chapter.title;
    const isTypingTitle = isTitleDirty();
    newVersionState = offered;
    chapter = fresh;
    if (titleChanged) showChapterTitle(isTypingTitle);
    needsResave = Boolean(fresh.needs_resave);
    if (freshOverview) {
      overviewReadSeq = seq;
      applyOverview(freshOverview);
    }
    if (bannerChanged) renderSafetyBanners();
    if (freshOverview || ledgerChanged || bannerChanged) {
      updateChronSideBlock();
      refreshEditorNextBar();
    }
  };
  // Vẽ lại một chương ở mục lục khi chữ của nó đổi
  const redrawTocItem = (c) => {
    const oldItem = tocItems.get(Number(c.id));
    if (!oldItem) return;
    const newItem = buildTocChapterButton(c);
    if (newItem.textContent === oldItem.textContent) tocItems.set(Number(c.id), oldItem);
    else {
      oldItem.replaceWith(newItem);
      _uiDrawRiver(newItem.parentElement);
    }
  };
  const applyOverview = (fresh) => {
    const row = (fresh.chapters || []).find((c) => Number(c.id) === Number(chapterId));
    if (!row) return;
    bookOverview = fresh;
    curOverviewChap = row;
    latestWrittenChap = findLatestWrittenChap();
    _updateFindingsButtonUi(findingsBtn, row);
    _refreshBookRailOverview(chapter.book_id, fresh);
    fresh.chapters.forEach(redrawTocItem);
  };
  let shownNextBarKey = "";
  const refreshEditorNextBar = () => {
    if (getRunBoxKey() !== shownRunBoxKey) {
      shownRunBoxKey = getRunBoxKey();
      _rerenderWritingRunBox();
    }
    if (!nextBarHost || typeof _evaluateEditorNextRule !== "function") return;
    const isLatestWritten = Boolean(
      latestWrittenChap && Number(latestWrittenChap.id) === Number(chapterId)
    );
    const nextEval = _evaluateEditorNextRule({
      currentChapterId: chapterId,
      currentChapterNumber: chapter.number,
      nextChapterNumber:
        (bookOverview && bookOverview.next_chapter_number) || Number(chapter.number || 0) + 1,
      activeBookRun,
      bookWorkCount: Number(bookOverview?.check_work_count || 0),
      currentWorkCount: curOverviewChap ? Number(curOverviewChap.work_count || 0) : 0,
      latestWrittenChapter: latestWrittenChap,
      isLatestWritten,
      saveConflict: Boolean(conflictState),
      hasLocalDraft: pendingDrafts.length > 0,
      hasNewVersion: Boolean(newVersionState),
      needsResave,
      ledgerUndonePending: Boolean(chapter.ledger_undone_pending),
    });
    shell.classList.toggle("is-editing", isDirty || isTitleDirty());
    // Dòng không đổi thì để yên nút: rời ô tên chương là vẽ lại, đúng lúc tác giả đang bấm nút này
    const barKey = JSON.stringify([nextEval.rule, activeBookRun?.id, activeChapterRun?.id, _pendingWritingRunActionId]);
    if (barKey === shownNextBarKey && nextBarHost.firstChild) return;
    shownNextBarKey = barKey;
    nextBarHost.replaceChildren(
      _uiRenderNextBar({
        rule: nextEval.rule,
        onAction: (chosen, btn) => {
          const id = chosen && chosen.id;
          if (id === "running_here" && activeChapterRun && typeof showDraftStream === "function") {
            showDraftStream(activeChapterRun.id, { userTriggered: true });
          } else if (id === "outline_waiting" && activeBookRun && Number(activeBookRun.chapter_id) !== Number(chapterId)) {
            navigateTo(`#/chapters/${activeBookRun.chapter_id}/edit`);
          } else if (id === "outline_waiting") {
            isOutlineAside = false;
            syncOutlineBoxVisibility();
            window.scrollTo({ top: 0, behavior: "instant" });
          } else if (id === "run_error" && activeBookRun && !btn.disabled) {
            _showRunResuming(btn, activeBookRun);
            shownNextBarKey = ""; // nút vừa đổi chữ, lần sau phải vẽ lại
            _triggerResumeRunFromUi(runBox, chapterId, _writingRunGeneration, activeBookRun, false);
          } else if (id === "cur_needs_resave") {
            chronCollapsible.row.classList.add("is-open");
            chronSaveBtn.click();
          } else if (id === "cur_has_work") {
            navigateTo(`#/chapters/${chapterId}/findings`);
          } else if (id === "last_has_work" && latestWrittenChap) {
            navigateTo(`#/chapters/${latestWrittenChap.id}/findings`);
          } else if (id === "write_next" && typeof _openStartWritingRunDialog === "function") {
            _openStartWritingRunDialog({
              bookId: chapter.book_id,
              chapterId: bookOverview ? bookOverview.next_chapter_id || null : null,
              chapterNumber: (bookOverview && bookOverview.next_chapter_number) || Number(chapter.number || 0) + 1,
              prevResaveChapter: bookOverview ? bookOverview.previous_resave_chapter || null : null,
            });
          }
        },
      })
    );
    if (nextEval.ruleId === "run_error" && activeBookRun?.id === _pendingWritingRunActionId) {
      _showRunResuming(nextBarHost.querySelector("button"), activeBookRun);
    }
  };

  // Tác giả bấm sang trang viết khi dàn ý còn chờ duyệt thì ở lại đó tới khi tự quay về
  let isOutlineAside = false;
  const syncOutlineBoxVisibility = () => {
    const isWaitingHere = Boolean(
      activeChapterRun &&
        Number(activeChapterRun.chapter_id) === Number(chapterId) &&
        activeChapterRun.status === "awaiting_outline_approval"
    );
    const isOutlineDue = isWaitingHere || Boolean(outlineScreen._isRedoing);
    if (!isOutlineDue) isOutlineAside = false;
    const isOutlineShown = isOutlineDue && !isOutlineAside;
    outlineScreen.hidden = !isOutlineShown;
    outlineScreen.classList.toggle("hidden", !isOutlineShown);
    shell.hidden = isOutlineShown;
    shell.classList.toggle("hidden", isOutlineShown);
    outlineBox.hidden = true;
    outlineBox.classList.add("hidden");
  };

  const updateChronSideBlock = () => {
    const isMiddleLocked = Boolean(chapter && chapter.middle_locked);
    const hasSum = Boolean(chapter && chapter.summarized_chapter_version_id);
    const sumTime =
      curOverviewChap && curOverviewChap.summarized_at
        ? formatTimeVi(curOverviewChap.summarized_at)
        : "";
    const scCount = curOverviewChap ? Number(curOverviewChap.summarized_scene_count || 0) : 0;
    const evCount = curOverviewChap ? Number(curOverviewChap.summarized_event_count || 0) : 0;
    if (hasSum) {
      const msgKey = needsResave ? "w_chron_line_stale" : "w_chron_line";
      chronTextEl.textContent =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage(msgKey, { time: sumTime || "trước đó", s: scCount, k: evCount }).title
          : `Biên niên ghi lúc ${sumTime || "trước đó"}: ${scCount} cảnh, ${evCount} sự kiện.`;
      chronCollapsible.summaryEl.textContent = _uiGetMessage(
        needsResave ? "ed_ledger_stale" : "ed_ledger_fresh"
      ).title;
    } else {
      chronTextEl.textContent = "Chương này chưa ghi biên niên.";
      chronCollapsible.summaryEl.textContent = "Chưa ghi";
    }
    chronCollapsible.summaryEl.classList.toggle("is-due", hasSum && needsResave);
    if (isMiddleLocked) {
      chronSaveBtn.disabled = true;
      chronLockNote.classList.remove("hidden");
      chronLockNote.textContent =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("w_chron_locked").title
          : "Chỉ chương mới nhất mới lưu lại biên niên được.";
    } else {
      chronSaveBtn.disabled = isSummarizing || !(currentVersionId && currentContent.trim().length > 0);
      chronLockNote.classList.add("hidden");
    }
  };

  const chronErrorHost = document.createElement("div");
  chronErrorHost.className = "editor-chron-error-host";
  if (chronSaveBtn && chronSaveBtn.parentNode) {
    chronSaveBtn.parentNode.appendChild(chronErrorHost);
  }

  const _handleChronSummarizeError = (err, retryFn, hostEl) => {
    const errCode = String((err && err.code) || "");
    const errKind = String((err && err.error_kind) || "");
    const status = Number((err && err.status) || 0);
    const isAiCallError =
      Boolean(errKind) ||
      errCode.startsWith("ai_err_") ||
      errCode === "er_ai_action" ||
      errCode === "ch_chron_update_failed" ||
      status >= 500;
    if (!isAiCallError) {
      showSaveError(err);
      return;
    }
    const chronFailMsg =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("w_chron_failed")
        : {
            title: "Chưa ghi được biên niên.",
            body: "Sổ truyện vẫn như trước. Thử lại; nếu vẫn lỗi, xem lần gọi để biết AI đã trả gì.",
            button: "Thử lại",
          };
    const aiReasonTitle =
      errKind && typeof _getAiErrorMessageInfo === "function"
        ? _getAiErrorMessageInfo(errKind, err && err.rawDetail).title
        : errCode.startsWith("ai_err_") &&
          typeof _uiGetMessage === "function"
        ? _uiGetMessage(errCode, { s: 60 }).title
        : "";
    const errBox = document.createElement("div");
    errBox.className = "msg err ai-mt-8";
    if (typeof _uiCreateIcon === "function") {
      errBox.appendChild(_uiCreateIcon("i-warn", "ic"));
    }
    const errInner = document.createElement("div");
    const errTitle = document.createElement("div");
    errTitle.className = "msg-t";
    errTitle.textContent = aiReasonTitle
      ? `${chronFailMsg.title} ${aiReasonTitle}`
      : chronFailMsg.title;
    errInner.appendChild(errTitle);
    if (chronFailMsg.body) {
      const errBody = document.createElement("div");
      errBody.textContent = chronFailMsg.body;
      errInner.appendChild(errBody);
    }
    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "btn btn-sm ai-mt-6";
    retryBtn.textContent = chronFailMsg.button || "Thử lại";
    retryBtn.addEventListener("click", retryFn);
    errInner.appendChild(retryBtn);
    errBox.appendChild(errInner);
    if (hostEl) {
      hostEl.replaceChildren(errBox);
    }
    showToast(chronFailMsg.title, {
      isError: true,
      actionLabel: chronFailMsg.button || "Thử lại",
      onAction: retryFn,
    });
  };

  chronSaveBtn.addEventListener("click", async () => {
    if (isSummarizing || Boolean(chapter && chapter.middle_locked)) return;
    if (isDirty) {
      const dirtyMsg =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("w_chron_dirty_confirm")
          : { title: "Chương còn chữ chưa lưu. Vẫn ghi biên niên?", body: "", button: "Vẫn ghi biên niên" };
      const ok =
        typeof _uiConfirm === "function"
          ? await _uiConfirm({
              title: dirtyMsg.title,
              body: dirtyMsg.body,
              confirmLabel: dirtyMsg.button || "Vẫn ghi biên niên",
              cancelLabel: "Thôi",
              trigger: chronSaveBtn,
            })
          : false;
      if (!ok) return;
    }
    isSummarizing = true;
    chronErrorHost.replaceChildren();
    chronSaveBtn.disabled = true;
    chronSaveBtn.textContent =
      typeof _uiGetMessage === "function" ? _uiGetMessage("w_chron_running").title : "Đang ghi biên niên…";
    try {
      const res = await callApi(`/api/chapters/${chapterId}/summarize`, {
        method: "POST",
        silentError: true,
      });
      const droppedCount = Number(res.dropped_events || 0);
      let msg =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("w_chron_done", { s: Number(res.scenes || 0), k: Number(res.events || 0) }).title
          : `Đã lưu lại biên niên: ${Number(res.scenes || 0)} cảnh, ${Number(res.events || 0)} sự kiện.`;
      if (droppedCount > 0 && typeof _uiGetMessage === "function") {
        msg += ` ${_uiGetMessage("w_chron_dropped", { d: droppedCount }).title}`;
      }
      showToast(msg);
      needsResave = false;
      await reloadChapterInfo();
    } catch (err) {
      _handleChronSummarizeError(err, () => chronSaveBtn.click(), chronErrorHost);
    } finally {
      isSummarizing = false;
      chronSaveBtn.textContent = "Lưu lại biên niên";
      updateChronSideBlock();
      refreshEditorNextBar();
    }
  });

  const middleLockedChapterIds = new Set(
    (bookOverview && Array.isArray(bookOverview.chapters)
      ? bookOverview.chapters
      : []
    )
      .filter((c) => Boolean(c && c.middle_locked))
      .map((c) => Number(c.id))
  );
  if (chapter && chapter.middle_locked) {
    middleLockedChapterIds.add(Number(chapter.id));
  }

  if (typeof _setWritingRunChapterContext === "function") {
    _setWritingRunChapterContext({
      bookId: chapter.book_id,
      chapterNumber: chapter.number,
      middleLocked: Boolean(curOverviewChap?.middle_locked || chapter.middle_locked),
      middleLockedChapterIds,
      latestRun: curOverviewChap?.writing_run,
      hasText: Boolean(currentContent && currentContent.trim().length > 0),
      get workCount() {
        return curOverviewChap ? Number(curOverviewChap.work_count || 0) : 0;
      },
      get ledgerState() {
        return getLedgerState();
      },
      prevResaveChapter: bookOverview ? bookOverview.previous_resave_chapter || null : null,
      onOpenLiveDraft: (runObj) => {
        if (runObj && runObj.id && typeof showDraftStream === "function") {
          showDraftStream(runObj.id, { userTriggered: true });
        }
      },
      onOpenOutline: () => {
        outlineBox.hidden = false;
        outlineBox.classList.remove("hidden");
      },
      onChipSync: (chipText) => {
        // Không có lượt nào dở thì nút chỉ là lối mở cột bên
        const isQuiet = ["run_tag_done", "run_tag_idle"].some(
          (key) => chipText === _uiGetMessage("run_chip", { state: _uiGetMessage(key).title }).title
        );
        _setBarButton(runChipBtn, "i-panel", isQuiet ? _uiGetMessage("ed_side_panel").title : chipText);
      },
    });
  }

  if (typeof renderWritingRunBox === "function") {
    renderWritingRunBox(runBox, chapterId);
  }
  if (typeof renderOutlineReview === "function") {
    renderOutlineReview(outlineScreen, chapterId, runBox, {
      onDone: (reason, opener) => {
        if (reason === "open_pack") {
          openContextPackDrawer("outline", opener);
          return;
        }
        if (reason === "open_editor") isOutlineAside = true;
        if (reason === "approved") activeChapterRun = opener || null;
        syncOutlineBoxVisibility();
        refreshEditorNextBar();
        if (reason === "approved" && typeof renderWritingRunBox === "function") {
          renderWritingRunBox(runBox, chapterId);
        }
        window.scrollTo({ top: 0, behavior: "instant" });
        if (reason === "open_editor") nextBarHost.querySelector("button")?.focus({ preventScroll: true });
      },
    });
  }
  syncOutlineBoxVisibility();
  updateChronSideBlock();
  _updateFindingsButtonUi(findingsBtn, curOverviewChap);
  refreshEditorNextBar();

  const syncOutlineSummarizeBar = () => {
    if (!outlineBox.isConnected) return;
    if (_activeOutlineObserver) {
      _activeOutlineObserver.disconnect();
    }

    const oldBars = outlineBox.querySelectorAll("[data-summarize-bar]");
    for (const oldBar of oldBars) {
      oldBar.remove();
    }

    const hasSavedText =
      currentVersionId !== null &&
      currentVersionId !== undefined &&
      currentContent.trim().length > 0;
    const isMiddleLocked = Boolean(chapter && chapter.middle_locked);
    const isLedgerUndonePending = Boolean(
      chapter && chapter.ledger_undone_pending
    );

    if (hasSavedText || isLedgerUndonePending) {
      const wrap = document.createElement("div");
      wrap.setAttribute("data-summarize-bar", "1");

      if (hasSavedText) {
        const bar = document.createElement("div");
        bar.className = "editor-summarize-bar";

        if (needsResave) {
          const resaveBadge = document.createElement("span");
          resaveBadge.className = "badge badge-current";
          resaveBadge.textContent = "Cần lưu lại biên niên";
          bar.appendChild(resaveBadge);
        }

        const summarizeBtn = document.createElement("button");
        summarizeBtn.type = "button";
        summarizeBtn.className = "btn";
        summarizeBtn.disabled = isSummarizing;
        summarizeBtn.textContent = isSummarizing
          ? "Đang ghi biên niên…"
          : "Lưu lại biên niên";

        summarizeBtn.addEventListener("click", async () => {
          if (isSummarizing || isMiddleLocked) return;
          if (isDirty) {
            const dirtyMsg =
              typeof _uiGetMessage === "function"
                ? _uiGetMessage("w_chron_dirty_confirm")
                : {
                    title: "Chương còn chữ chưa lưu. Vẫn ghi biên niên?",
                    body: "Biên niên sẽ ghi theo bản đã lưu gần nhất.",
                    button: "Vẫn ghi biên niên",
                  };
            const ok =
              typeof _uiConfirm === "function"
                ? await _uiConfirm({
                    title: dirtyMsg.title,
                    body: dirtyMsg.body,
                    confirmLabel: dirtyMsg.button || "Vẫn ghi biên niên",
                    cancelLabel: "Thôi",
                    trigger: summarizeBtn,
                  })
                : false;
            if (!ok) {
              return;
            }
          }
          isSummarizing = true;
          summarizeBtn.disabled = true;
          summarizeBtn.textContent = "Đang ghi biên niên…";
          try {
            const res = await callApi(`/api/chapters/${chapterId}/summarize`, {
              method: "POST",
              silentError: true,
            });
            chronErrorHost.replaceChildren();
            const droppedCount = Number(res.dropped_events || 0);
            let msg = `Đã lưu biên niên: ${Number(res.scenes || 0)} cảnh, ${Number(res.events || 0)} sự kiện.`;
            if (droppedCount > 0) {
              msg += ` Bỏ ${droppedCount} sự kiện vì câu trích không có trong chương.`;
            }
            showToast(msg);
            needsResave = false;
            await reloadChapterInfo();
          } catch (err) {
            _handleChronSummarizeError(err, () => summarizeBtn.click(), chronErrorHost);
          } finally {
            isSummarizing = false;
            syncOutlineSummarizeBar();
          }
        });

        if (isMiddleLocked && !isSummarizing) {
          const lockedWrap = document.createElement("div");
          lockedWrap.className = "locked";
          const lockedHint = document.createElement("span");
          lockedHint.className = "locked-why";
          const lockedReason =
            "Chỉ chương mới nhất được chạy AI lại hoặc xóa. Chương này vẫn sửa chữ tay được.";
          if (typeof _uiBindLockedButton === "function") {
            _uiBindLockedButton(summarizeBtn, lockedHint, lockedReason);
          } else {
            summarizeBtn.disabled = true;
            lockedHint.textContent = lockedReason;
          }
          lockedWrap.appendChild(summarizeBtn);
          lockedWrap.appendChild(lockedHint);
          bar.appendChild(lockedWrap);
        } else {
          bar.appendChild(summarizeBtn);
        }
        wrap.appendChild(bar);
      }

      if (isLedgerUndonePending) {
        const pendingHint = document.createElement("p");
        pendingHint.className = "form-hint";
        pendingHint.textContent =
          "Sổ của chương này đã hoàn tác. Chạy hết lượt viết hoặc bấm “Lưu lại biên niên” để cập nhật lại.";
        wrap.appendChild(pendingHint);
      }

      outlineBox.appendChild(wrap);
    }

    if (_activeOutlineObserver && outlineBox.isConnected) {
      _activeOutlineObserver.observe(outlineBox, { childList: true });
    }
  };

  if (typeof MutationObserver === "function") {
    _activeOutlineObserver = new MutationObserver(() => {
      syncOutlineSummarizeBar();
    });
  }
  syncOutlineSummarizeBar();

  let contextPackDirtyWarnHolder = null;

  const syncDrawerScrim = () => {
    drawerScrim.classList.toggle("hidden", !(historyOpen || contextPackOpen));
  };

  const closeHistoryDrawer = (restoreFocus = false) => {
    if (!historyOpen) return;
    historyOpen = false;
    historyDrawer.classList.add("hidden");
    syncDrawerScrim();
    if (restoreFocus) {
      historyBtn.focus();
    }
  };

  const closeContextPackDrawer = (restoreFocus = false) => {
    if (!contextPackOpen) return;
    contextPackOpen = false;
    contextPackDrawer.classList.add("hidden");
    contextPackDirtyWarnHolder = null;
    syncDrawerScrim();
    if (restoreFocus) {
      cpOpenBtn.focus();
    }
  };

  drawerScrim.addEventListener("click", () => {
    if (historyOpen) {
      closeHistoryDrawer(true);
    }
    if (contextPackOpen) {
      closeContextPackDrawer(true);
    }
  });

  const syncContextPackDirtyWarning = () => {
    if (!contextPackDirtyWarnHolder) return;
    contextPackDirtyWarnHolder.replaceChildren();
    if (isDirty) {
      const warnEl = document.createElement("div");
      warnEl.className = "form-hint form-hint-danger context-pack-dirty-warning";
      warnEl.textContent =
        "Chương có thay đổi chưa lưu — gói chưa gồm phần này.";
      contextPackDirtyWarnHolder.appendChild(warnEl);
    }
  };

  // ---------- lưu: tên và chữ riêng nhau, chung một dấu và một nút ----------
  const getPartState = (failed, saving, dirty) =>
    failed ? "error" : saving ? "saving" : dirty ? "dirty" : "saved";
  const getSaveParts = () => ({
    title: getPartState(titleSaveFailed, isSavingTitle, isTitleDirty()),
    text: getPartState(saveErrorState, isSaving, isDirty),
  });
  const describeBothParts = () => {
    const parts = getSaveParts();
    const describe = (state, savedAt, neverSaved) => {
      if (state === "error") return _uiGetMessage("save_part_failed").title;
      if (state === "saving") return _uiGetMessage("save_part_saving").title;
      if (state === "dirty") return _uiGetMessage("save_part_dirty").title;
      return savedAt ? _uiGetMessage("save_part_saved", { time: formatTimeVi(savedAt) }).title : neverSaved;
    };
    return _uiGetMessage("save_both", {
      a: describe(parts.title, titleSavedAt, "đã lưu"),
      b: describe(parts.text, lastSavedTime, "chưa có bản lưu"),
    }).title;
  };
  const renderSaveState = (playStamp) => {
    const parts = getSaveParts();
    // Dấu chung báo phần còn dở hơn
    const state = ["error", "dirty", "saving", "saved"].find((s) => s === parts.title || s === parts.text);
    const savedAt = [titleSavedAt, lastSavedTime]
      .filter(Boolean)
      .sort((a, b) => new Date(b) - new Date(a))[0];
    let label = savedAt ? formatTimeVi(savedAt) : "";
    if (state === "error") {
      const failed = [parts.title === "error" && "tên chương", parts.text === "error" && "chữ chương"];
      label = _uiGetMessage("save_failed", { field: failed.filter(Boolean).join(" và ") }).title;
    } else if (state !== "saved") {
      label = _uiGetMessage(state === "dirty" ? "w_save_dirty" : "w_saving").title;
    }
    _uiUpdateSaveMark(saveMarkWrap, {
      state,
      timeText: label,
      play: playStamp && state === "saved" && Boolean(savedAt),
    });
    if (state === "saved" && !savedAt) {
      saveMarkWrap.querySelector(".save-t").textContent = _uiGetMessage("w_no_version").title;
    }
    saveMarkWrap.title = describeBothParts();
    saveBtn.textContent = state === "error" ? _uiGetMessage("save_failed").button : "Lưu";
    saveBtn.className = state === "error" || state === "dirty" ? "btn btn-primary" : "btn is-idle";
  };
  const showSaveError = (e) => {
    if (typeof _uiShowApiErrorBanner === "function" && e && e.resolved) {
      _uiShowApiErrorBanner(e.resolved);
    } else {
      showToast((e && (e.detail || e.message)) || "Chưa lưu được.", true);
    }
  };

  // Tên đã lưu đổi: hiện ở mọi chỗ đang ghi tên. keepInput: tác giả đang gõ tên khác thì để yên ô
  const showChapterTitle = (keepInput = false) => {
    if (!keepInput) titleInput.value = getSavedTitle();
    headingEl.textContent = headingText();
    barTitle.textContent = headingText();
    syncTopbarTitle();
    const row = curOverviewChap || bookChapters.find((c) => Number(c.id) === Number(chapterId));
    if (row) redrawTocItem(row);
  };
  const keepOldTitle = () => {
    titleInput.value = getSavedTitle();
    titleSaveFailed = false;
    showToast(_uiGetMessage("ch_title_kept").title);
    updateStatusDisplay();
  };
  const saveTitleNow = async () => {
    if (isStaleLoad()) return false;
    const title = cleanTitle(titleInput.value);
    if (!title && getSavedTitle()) {
      keepOldTitle();
      return true;
    }
    if (!isTitleDirty()) {
      titleInput.value = getSavedTitle();
      titleSaveFailed = false;
      updateStatusDisplay();
      return true;
    }
    isSavingTitle = true;
    titleSaveFailed = false;
    updateStatusDisplay();
    let saved = null;
    try {
      saved = await callApi(`/api/chapters/${chapterId}`, {
        method: "PATCH",
        body: { title },
        silentError: true,
      });
    } catch (e) {
      titleSaveFailed = true;
      if (!isStaleLoad()) showSaveError(e);
    }
    isSavingTitle = false;
    if (isStaleLoad()) return Boolean(saved);
    if (saved) {
      // Câu trả lời đang chờ có thể còn mang tên cũ: bỏ, rồi hỏi lại
      reloadSeq += 1;
      appliedSeq = reloadSeq;
      chapter = { ...chapter, title: saved.title };
      titleSavedAt = new Date().toISOString();
      showChapterTitle(cleanTitle(titleInput.value) !== title);
    }
    updateStatusDisplay(Boolean(saved));
    reloadChapterInfo(false);
    return Boolean(saved);
  };
  // Lần lưu sau đợi lần trước xong, để tên gõ sau luôn là tên cuối cùng
  const saveTitle = () => {
    titleQueue = titleQueue.then(saveTitleNow);
    return titleQueue;
  };
  // Nút Lưu và Ctrl+S: lưu mọi phần còn dở, phần này hỏng không kéo phần kia theo
  const saveAll = async (opts = {}) => {
    const hasTitle = isTitleDirty();
    const hasText = textarea.value !== currentContent;
    if (!hasTitle && !hasText) {
      if (!isSavingTitle && !isSaving) showToast(_uiGetMessage("save_nothing").title);
      return true;
    }
    const results = await Promise.all([
      hasTitle ? saveTitle() : true,
      hasText ? performSave(opts) : true,
    ]);
    return results.every(Boolean);
  };

  titleInput.addEventListener("input", () => {
    if (titleInput.value.includes("\n")) titleInput.value = titleInput.value.replace(/\s*\n\s*/g, " ");
    titleSaveFailed = false;
    updateStatusDisplay();
  });
  titleInput.addEventListener("blur", () => saveTitle());
  titleInput.addEventListener("keydown", (ev) => {
    if (ev.isComposing) return;
    if (ev.key === "Enter") {
      ev.preventDefault();
      titleInput.blur();
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      titleInput.value = getSavedTitle();
      titleInput.blur();
    }
  });

  const updateStatusDisplay = (playStamp = false) => {
    const words = countWordsVi(textarea.value);
    wordCountSpan.textContent =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("w_words", { k: _uiFmtInt(words) }).title
        : `${words} chữ`;
    renderSaveState(playStamp);
    shell.classList.toggle("is-editing", isDirty || isTitleDirty());
    syncContextPackDirtyWarning();
    updateChronSideBlock();
    refreshEditorNextBar();
  };

  const describeNewVersion = () => {
    const nv = newVersionState.serverVer;
    const isRunSource =
      nv.source === "ai_draft" || nv.source === "ai_refine" || nv.source === "ai_patch";
    const whoLabel = isRunSource ? "Lượt viết" : "Bạn ở thẻ khác";
    const nvTime = nv.created_at ? formatTimeVi(nv.created_at) : "";
    const nMsg = _uiGetMessage("sf_new_version", {
      who: whoLabel,
      n: chapter.number || "",
      time: nvTime,
    });
    return { nv, whoLabel, nvTime, nMsg };
  };

  const openNewVersion = () => {
    // Đang gõ dở thì giữ chữ ấy làm bản nháp, khung bản nháp hiện ngay sau đó
    const typedDraft = textarea.value !== currentContent ? makeOwnDraft(textarea.value) : null;
    setOpenVersion(newVersionState.serverVer);
    if (typedDraft && typedDraft.content !== currentContent) pendingDrafts.unshift(typedDraft);
    textarea.value = currentContent;
    isDirty = false;
    dirtyStartedAt = null;
    storeDrafts();
    updateStatusDisplay();
    renderSafetyBanners();
    // Nơi lưu bản này có thể đã ghi sổ theo nó: đọc lại mốc ghi sổ
    reloadChapterInfo();
    return reloadPaperMarks();
  };

  const renderSafetyBanners = () => {
    bannerHost.replaceChildren();
    if (typeof _uiRenderSafetyBanner !== "function") {
      bannerHost.hidden = true;
      return;
    }

    // Mỗi lúc một khung, việc gấp nhất trước; xử lý xong thì lần vẽ sau hiện khung kế
    if (conflictState && conflictState.serverVer) {
      const sv = conflictState.serverVer;
      const isRunSource =
        sv.source === "ai_draft" || sv.source === "ai_refine" || sv.source === "ai_patch";
      const whereLabel =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage(isRunSource ? "sf_where_run" : "sf_where_tab").title
          : isRunSource
            ? "lượt viết"
            : "một thẻ khác";
      const svTime = sv.created_at ? formatTimeVi(sv.created_at) : "";
      const cMsg =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_conflict", {
              n: chapter.number || "",
              where: whereLabel,
              time: svTime,
            })
          : { title: "Chưa lưu: chương vừa được lưu ở nơi khác.", body: "" };

      const keepMineLabel =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_keep_mine").title
          : "Giữ bản của tôi";
      const useTheirsLabel =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_use_theirs").title
          : "Dùng bản vừa lưu";

      bannerHost.appendChild(
        _uiRenderSafetyBanner({
          kind: "err",
          title: cMsg.title,
          body: cMsg.body,
          actions: [
            {
              label: "So hai bản",
              primary: true,
              onClick: (btn) => {
                if (typeof _uiOpenDrawer !== "function" || typeof _uiBuildDiffDrawerContent !== "function") {
                  return;
                }
                const diffTitle =
                  typeof _uiGetMessage === "function"
                    ? _uiGetMessage("sf_diff_conflict").title
                    : "Bản của bạn và bản vừa lưu";
                _uiOpenDrawer({
                  title: diffTitle,
                  subtitle: `Chương ${chapter.number}`,
                  trigger: btn,
                  bodyNode: _uiBuildDiffDrawerContent({
                    leftLabel: "Của bạn",
                    rightLabel: `Vừa lưu ở ${whereLabel}, ${svTime}`,
                    leftText: textarea.value,
                    rightText: sv.content || "",
                  }),
                });
              },
            },
            {
              label: keepMineLabel,
              onClick: async (btn) => {
                btn.disabled = true;
                const keptMsg =
                  typeof _uiGetMessage === "function"
                    ? _uiGetMessage("sf_kept_mine").title
                    : "Đã lưu bản của bạn.";
                await performSave({
                  overrideBaseVersionId: sv.id,
                  customToast: keptMsg,
                });
                btn.disabled = false;
              },
            },
            {
              label: useTheirsLabel,
              onClick: async (btn) => {
                if (isSaving) return;
                isSaving = true;
                btn.disabled = true;
                saveBtn.disabled = true;
                try {
                  await callApi(`/api/chapters/${chapterId}/chapter_versions`, {
                    method: "POST",
                    body: {
                      content: textarea.value,
                      base_chapter_version_id: sv.id,
                    },
                  });
                  const restoredVer = await callApi(
                    `/api/chapters/${chapterId}/chapter_versions/${sv.id}/restore`,
                    { method: "POST" }
                  );
                  setOpenVersion(restoredVer);
                  textarea.value = currentContent;
                  isDirty = false;
                  dirtyStartedAt = null;
                  storeDrafts();
                  updateStatusDisplay();
                  renderSafetyBanners();
                  syncOutlineSummarizeBar();
                  const usedMsg =
                    typeof _uiGetMessage === "function"
                      ? _uiGetMessage("sf_used_theirs").title
                      : "Trang đã hiện bản vừa lưu.";
                  showToast(usedMsg);
                  await reloadPaperMarks();
                  if (historyOpen) {
                    await refreshHistoryDrawer();
                  }
                } catch (_err) {
                  // Lỗi đã hiện qua callApi
                } finally {
                  isSaving = false;
                  btn.disabled = false;
                  saveBtn.disabled = false;
                  updateStatusDisplay();
                  reloadChapterInfo(false);
                }
              },
            },
          ],
        })
      );
    } else if (pendingDrafts.length) {
      const pendingDraft = pendingDrafts[0];
      const savedTime = lastSavedTime ? formatTimeVi(lastSavedTime) : "chưa lưu";
      const draftTime = pendingDraft.saved_at ? formatTimeVi(pendingDraft.saved_at) : "";
      const isOlder =
        (pendingDraft.base_chapter_version_id ?? null) !== (currentVersionId ?? null) ||
        Boolean(
          lastSavedTime &&
            pendingDraft.saved_at &&
            new Date(lastSavedTime).getTime() > new Date(pendingDraft.saved_at).getTime()
        );
      const diffK =
        typeof _uiCountChangedParagraphs === "function"
          ? _uiCountChangedParagraphs(currentContent, pendingDraft.content)
          : 1;
      const dMsg =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage(isOlder ? "sf_draft_older" : lastSavedTime ? "sf_draft_found" : "sf_draft_first", {
              time: draftTime,
              k: diffK,
              saved: savedTime,
            })
          : { title: "Trình duyệt còn giữ bản nháp chưa lưu.", body: "" };
      const whereNote =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_draft_where").title
          : "";
      const useLbl =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_draft_use").title
          : "Dùng lại chữ chưa lưu";
      const cmpLbl =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_compare").title
          : "Xem khác gì";
      const dropLbl =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_draft_drop").title
          : "Bỏ bản nháp";

      bannerHost.appendChild(
        _uiRenderSafetyBanner({
          kind: "info",
          title: dMsg.title,
          body: dMsg.body,
          note: whereNote,
          actions: [
            {
              label: useLbl,
              primary: true,
              onClick: () => {
                refreshPendingDrafts();
                const draft = pendingDrafts.shift();
                const used = ownDraftTokens.has(draft.draft_token)
                  ? draft
                  : makeOwnDraft(draft.content, {
                      base_chapter_version_id: draft.base_chapter_version_id,
                      saved_at: draft.saved_at,
                    });
                // Chữ đang có trên giấy mà chưa lưu thì thành bản nháp chờ, không chỉ trông vào Ctrl+Z
                const typed =
                  textarea.value !== currentContent && textarea.value !== used.content
                    ? makeOwnDraft(textarea.value)
                    : null;
                if (typed) pendingDrafts.unshift(typed);
                undoStack.push({ state: _snapshot(0, 0), index: 0, offset: 0, draftSwap: { used, typed } });
                redoStack.length = 0;
                textarea.value = used.content;
                isDirty = textarea.value !== currentContent;
                if (isDirty && !dirtyStartedAt) {
                  dirtyStartedAt = used.saved_at || new Date().toISOString();
                }
                storeDrafts((d) => d.draft_token === draft.draft_token && d.content === draft.content);
                updateStatusDisplay();
                renderSafetyBanners();
                // Nút vừa bấm đã mất: đưa con trỏ về giấy để Ctrl+Z chạy được ngay
                parasHost.querySelector("p.para-p")?.focus({ preventScroll: true });
                const usedToast =
                  typeof _uiGetMessage === "function"
                    ? _uiGetMessage("sf_draft_used").title
                    : "Đã đưa chữ chưa lưu trở lại.";
                showToast(usedToast);
              },
            },
            {
              label: cmpLbl,
              onClick: (btn) => {
                if (typeof _uiOpenDrawer !== "function" || typeof _uiBuildDiffDrawerContent !== "function") {
                  return;
                }
                const diffTitle =
                  typeof _uiGetMessage === "function"
                    ? _uiGetMessage("sf_diff_draft").title
                    : "Bản nháp và bản đã lưu";
                _uiOpenDrawer({
                  title: diffTitle,
                  subtitle: `Chương ${chapter.number}`,
                  trigger: btn,
                  bodyNode: _uiBuildDiffDrawerContent({
                    leftLabel: `Bản nháp, ${draftTime}`,
                    rightLabel: lastSavedTime ? `Đã lưu, ${savedTime}` : "Chưa có bản lưu",
                    leftText: pendingDraft.content,
                    rightText: currentContent,
                  }),
                });
              },
            },
            {
              label: dropLbl,
              quiet: true,
              onClick: () => {
                // Bản nháp vừa có thêm chữ mà khung chưa kịp hiện thì chưa bỏ: cho xem bản mới trước
                if (refreshPendingDrafts()) {
                  renderSafetyBanners();
                  return;
                }
                pendingDrafts.shift();
                storeDrafts((d) => d.content === pendingDraft.content);
                renderSafetyBanners();
                const dropKey = isDirty ? "sf_draft_dropped_typing" : lastSavedTime ? "sf_draft_dropped" : "sf_draft_dropped_new";
                showToast(_uiGetMessage(dropKey, { saved: savedTime }).title);
              },
            },
          ],
        })
      );
    } else if (newVersionState && newVersionState.serverVer) {
      const { nv, whoLabel, nvTime, nMsg } = describeNewVersion();
      const openLbl =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_new_open").title
          : "Mở bản mới";

      bannerHost.appendChild(
        _uiRenderSafetyBanner({
          kind: "info",
          title: nMsg.title,
          body: nMsg.body,
          actions: [
            {
              label: openLbl,
              primary: true,
              onClick: () => {
                openNewVersion();
                showToast(_uiGetMessage("sf_new_opened", { n: chapter.number || "" }).title);
              },
            },
            {
              label: "So hai bản",
              onClick: (btn) => {
                if (typeof _uiOpenDrawer !== "function" || typeof _uiBuildDiffDrawerContent !== "function") {
                  return;
                }
                const diffTitle =
                  typeof _uiGetMessage === "function"
                    ? _uiGetMessage("sf_diff_conflict").title
                    : "Bản của bạn và bản vừa lưu";
                _uiOpenDrawer({
                  title: diffTitle,
                  subtitle: `Chương ${chapter.number}`,
                  trigger: btn,
                  bodyNode: _uiBuildDiffDrawerContent({
                    leftLabel: "Bản đang hiện",
                    rightLabel: `${whoLabel}, ${nvTime}`,
                    leftText: textarea.value,
                    rightText: nv.content || "",
                  }),
                });
              },
            },
          ],
        })
      );
    } else if (
      activeChapterRun &&
      Object.prototype.hasOwnProperty.call(_EDITOR_STEP_WORDS, activeChapterRun.status)
    ) {
      const stepWord = _EDITOR_STEP_WORDS[activeChapterRun.status];
      const runMsg =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_run_editing", {
              step: stepWord,
              n: chapter.number || "",
            })
          : { title: `Máy đang ${stepWord} chương ${chapter.number || ""}.`, body: "" };
      const stopLbl =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_run_stop").title
          : "Dừng lượt viết để sửa tay";
      const waitLbl =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("sf_run_wait").title
          : "Chờ máy xong";

      bannerHost.appendChild(
        _uiRenderSafetyBanner({
          kind: "warn",
          title: runMsg.title,
          body: runMsg.body,
          actions: [
            {
              label: stopLbl,
              icon: "i-stop",
              onClick: async (btn) => {
                btn.disabled = true;
                try {
                  const stoppedRun = await callApi(
                    `/api/writing_runs/${activeChapterRun.id}/stop`,
                    { method: "POST" }
                  );
                  if (stoppedRun && typeof _syncWritingRunImmediate === "function") {
                    _syncWritingRunImmediate(stoppedRun);
                  }
                  const stoppedToast =
                    typeof _uiGetMessage === "function"
                      ? _uiGetMessage("sf_run_stopped", {
                          step: stepWord,
                          n: chapter.number || "",
                        }).title
                      : "Đã dừng lượt viết.";
                  showToast(stoppedToast);
                } catch (_err) {
                  btn.disabled = false;
                }
              },
            },
            {
              label: waitLbl,
              quiet: true,
              onClick: () => {
                waitingForRunDone = true;
                const waitToast =
                  typeof _uiGetMessage === "function"
                    ? _uiGetMessage("sf_run_wait_ok", { step: stepWord }).title
                    : `Trang sẽ báo khi bước ${stepWord} xong.`;
                showToast(waitToast);
              },
            },
          ],
        })
      );
    } else if (showMiddleNotice) {
      const midNotice = _uiGetMessage("w_middle_notice");
      bannerHost.appendChild(
        _uiRenderSafetyBanner({
          kind: "info",
          title: midNotice.title,
          body: midNotice.body,
          actions: [
            {
              label: _uiGetMessage("narrow_note").button,
              onClick: () => {
                showMiddleNotice = false;
                renderSafetyBanners();
              },
            },
          ],
        })
      );
    }

    bannerHost.hidden = bannerHost.childNodes.length === 0;
    renderDraftMarks();
  };

  function syncDraftMirrorScroll() {
    if (!draftMirror || draftMirror.hidden) return;
    draftMirror.scrollTop = textarea.scrollTop;
    draftMirror.scrollLeft = textarea.scrollLeft;
  }

  function renderDraftMarks() {
    if (!pendingDrafts.length) {
      draftMirror.replaceChildren();
      draftMirror.hidden = true;
      textareaWrap.classList.remove("has-draft-marks");
      if (typeof parasHost !== "undefined" && parasHost) {
        parasHost.querySelectorAll(".para.is-chg").forEach((el) => el.classList.remove("is-chg"));
      }
      return;
    }

    const viewText = textarea.value;
    const draftText = pendingDrafts[0].content || "";
    const viewParas =
      typeof _uiSplitParagraphs === "function" ? _uiSplitParagraphs(viewText) : [];
    const draftParas =
      typeof _uiSplitParagraphs === "function" ? _uiSplitParagraphs(draftText) : [];
    const ops =
      typeof _uiDiffParagraphs === "function"
        ? _uiDiffParagraphs(viewParas, draftParas)
        : [];

    const changedLeftIndices = new Set();
    for (const op of ops) {
      if (
        (op.type === "replace" || op.type === "delete") &&
        typeof op.leftIndex === "number"
      ) {
        changedLeftIndices.add(op.leftIndex);
      }
    }

    const insertBeforeLeftIndices = new Set();
    for (let idx = 0; idx < ops.length; idx += 1) {
      const op = ops[idx];
      if (op.type !== "insert") continue;
      let adjacentChanged = false;
      for (let back = idx - 1; back >= 0 && ops[back].type !== "equal"; back -= 1) {
        if (ops[back].type === "replace" || ops[back].type === "delete") {
          adjacentChanged = true;
          break;
        }
      }
      if (adjacentChanged) continue;
      let nextEqualLeft = null;
      for (let fwd = idx + 1; fwd < ops.length; fwd += 1) {
        if (ops[fwd].type === "replace" || ops[fwd].type === "delete") {
          adjacentChanged = true;
          break;
        }
        if (ops[fwd].type === "equal" && typeof ops[fwd].leftIndex === "number") {
          nextEqualLeft = ops[fwd].leftIndex;
          break;
        }
      }
      if (adjacentChanged) continue;
      insertBeforeLeftIndices.add(nextEqualLeft !== null ? nextEqualLeft : "end");
    }

    const tokens =
      typeof _uiTokenizeEditorLinesForMirror === "function"
        ? _uiTokenizeEditorLinesForMirror(viewText)
        : [];

    draftMirror.replaceChildren();
    if (tokens.length === 0) {
      if (draftText.trim() !== "" || viewText !== draftText) {
        const emptyMarker = document.createElement("div");
        emptyMarker.className = "editor-draft-para is-chg";
        emptyMarker.textContent = "\u200b";
        draftMirror.appendChild(emptyMarker);
      }
    } else {
      for (const tok of tokens) {
        if (tok.kind === "para") {
          if (insertBeforeLeftIndices.has(tok.paraIndex)) {
            const ins = document.createElement("div");
            ins.className = "editor-draft-ins";
            draftMirror.appendChild(ins);
          }
          const div = document.createElement("div");
          div.className = changedLeftIndices.has(tok.paraIndex)
            ? "editor-draft-para is-chg"
            : "editor-draft-para";
          div.setAttribute("data-para-index", String(tok.paraIndex));
          div.textContent = tok.rawText;
          draftMirror.appendChild(div);
        } else {
          const gap = document.createElement("div");
          gap.className = "editor-draft-gap";
          gap.textContent = tok.rawText || "\u200b";
          draftMirror.appendChild(gap);
        }
      }
      if (insertBeforeLeftIndices.has("end")) {
        const endIns = document.createElement("div");
        endIns.className = "editor-draft-ins";
        draftMirror.appendChild(endIns);
      }
    }

    draftMirror.hidden = false;
    textareaWrap.classList.add("has-draft-marks");
    syncDraftMirrorScroll();
  }

  textarea.addEventListener("scroll", syncDraftMirrorScroll);
  _activeEditorResizeHandler = () => {
    syncDraftMirrorScroll();
    // Từ màn hẹp sang rộng thì ngăn kéo Mục lục phải đóng, không thì lớp phủ còn lại một mình
    if (!isNarrowScreen() && chapCol.classList.contains("is-open")) {
      chapCol.classList.remove("is-open");
      _uiSyncScrim();
    }
    // Đang là cột mà màn thành hẹp thì đóng, không bật thành ngăn kéo che chữ
    if (sideOpen && isNarrowScreen() !== aiPanel.classList.contains("is-open")) {
      setSideOpen(!isNarrowScreen());
    }
  };
  window.addEventListener("resize", _activeEditorResizeHandler);

  if (_editorState) {
    _editorState.checkServerVersion = () => reloadChapterInfo(false);
  }

  updateStatusDisplay();
  renderSafetyBanners();

  textarea.addEventListener("input", () => {
    isDirty = textarea.value !== currentContent;
    if (isDirty && !dirtyStartedAt) {
      dirtyStartedAt = new Date().toISOString();
    } else if (!isDirty) {
      dirtyStartedAt = null;
    }
    if (saveErrorState) {
      saveErrorState = false;
    }
    updateStatusDisplay();
    if (pendingDrafts.length) {
      renderDraftMarks();
    }

    scheduleStoreDrafts();
    if (typeof _scheduleAutosave === "function") {
      _scheduleAutosave();
    }
  });

  // Lượt viết của các chương khác trong sách: đổi bước hoặc xong thì mục lục, thanh bên, Việc tiếp theo phải theo
  const getOtherRunsKey = (runs) =>
    runs
      .filter((run) => Number(run.chapter_id) !== Number(chapterId))
      .map((run) => `${run.id}:${run.status}`)
      .sort()
      .join("|");
  let shownOtherRunsKey = getOtherRunsKey(
    (bookOverview?.chapters || [])
      .filter((c) => c.writing_run && c.writing_run.status !== "done")
      .map((c) => ({ ...c.writing_run, chapter_id: c.id }))
  );
  if (typeof _setWritingRunUpdateListener === "function") {
    _setWritingRunUpdateListener((runs, curRun) => {
      if (isStaleLoad()) return;
      const prevRun = activeChapterRun;
      const prevRunningStep =
        prevRun && Object.prototype.hasOwnProperty.call(_EDITOR_STEP_WORDS, prevRun.status)
          ? prevRun.status
          : null;
      const nextRunningStep =
        curRun && Object.prototype.hasOwnProperty.call(_EDITOR_STEP_WORDS, curRun.status)
          ? curRun.status
          : null;

      activeChapterRun = curRun || null;
      const available = runs.filter((run) => {
        if (Number(run.book_id) !== Number(chapter.book_id)) return false;
        const ch = findOverviewChapter(run.chapter_id) || (run.chapter_id === chapterId ? chapter : null);
        return !(run.status === "error" && ch?.middle_locked);
      });
      activeBookRun = available.find((run) => run.chapter_id === chapterId) ||
        available.sort((a, b) => b.chapter_number - a.chapter_number)[0] || null;
      if (prevRunningStep && prevRunningStep !== nextRunningStep) {
        if (waitingForRunDone) {
          waitingForRunDone = false;
          const stepWord = _EDITOR_STEP_WORDS[prevRunningStep] || "máy";
          showToast(`Bước ${stepWord} đã xong.`);
        }
        reloadChapterInfo(!nextRunningStep);
      }
      const otherRunsKey = getOtherRunsKey(
        runs.filter((run) => Number(run.book_id) === Number(chapter.book_id))
      );
      if (otherRunsKey !== shownOtherRunsKey) {
        shownOtherRunsKey = otherRunsKey;
        reloadChapterInfo();
      }
      syncOutlineBoxVisibility();
      refreshEditorNextBar();
      renderSafetyBanners();
      openSideForRun(Number(activeBookRun?.chapter_id) === Number(chapterId) ? activeBookRun : null);
    });
  }

  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    _activeEditorVisibilityHandler = () => {
      if (!document.hidden && !isStaleLoad()) {
        reloadChapterInfo(false);
      }
    };
    document.addEventListener("visibilitychange", _activeEditorVisibilityHandler);
  }
  _activeEditorFocusHandler = () => {
    if (!isStaleLoad()) {
      reloadChapterInfo(false);
    }
  };
  window.addEventListener("focus", _activeEditorFocusHandler);

  const openContextPackDrawer = async (role, triggerBtn = null) => {
    if (historyOpen) {
      closeHistoryDrawer(false);
    }
    if (isNarrowScreen()) {
      setSideOpen(false);
    }
    contextPackOpen = false;
    contextPackDrawer.classList.add("hidden");
    contextPackDirtyWarnHolder = null;

    const stepChoices = [
      { value: "outline", label: "Lập dàn ý" },
      { value: "brief", label: "Chuẩn bị cảnh" },
      { value: "draft", label: "Viết chương" },
      { value: "summarize", label: "Biên niên" },
      { value: "update_state", label: "Cập nhật sổ truyện" },
    ];
    let currentRole = stepChoices.some((c) => c.value === role) ? role : "draft";

    const bodyNode = document.createElement("div");

    const stepField = document.createElement("div");
    stepField.className = "field ai-mb-14";
    const stepLblRow = document.createElement("div");
    stepLblRow.className = "f-label";
    const stepLbl = document.createElement("span");
    stepLbl.textContent = "Ở bước";
    stepLblRow.appendChild(stepLbl);
    if (typeof _uiCreateInfoButton === "function") {
      stepLblRow.appendChild(_uiCreateInfoButton("ed_pack_step", "Ở bước"));
    }
    stepField.appendChild(stepLblRow);

    const seg = document.createElement("div");
    seg.className = "seg";
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Bước");
    const segButtons = new Map();
    for (const ch of stepChoices) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = ch.label;
      btn.setAttribute("aria-pressed", ch.value === currentRole ? "true" : "false");
      btn.addEventListener("click", () => {
        if (currentRole === ch.value) return;
        currentRole = ch.value;
        for (const [k, b] of segButtons.entries()) {
          b.setAttribute("aria-pressed", k === currentRole ? "true" : "false");
        }
        cpRoleSelect.value = currentRole;
        loadAndRenderPack();
      });
      segButtons.set(ch.value, btn);
      seg.appendChild(btn);
    }
    stepField.appendChild(seg);
    bodyNode.appendChild(stepField);

    const dirtyHost = document.createElement("div");
    bodyNode.appendChild(dirtyHost);
    const contentHost = document.createElement("div");
    bodyNode.appendChild(contentHost);

    const packNote = document.createElement("p");
    packNote.className = "ai-note ai-mt-12";
    packNote.textContent =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("w_pack_note").title
        : "Gói dựng từ dữ liệu đã lưu. Bản giao của chương do bước Chuẩn bị cảnh soạn; bạn xem được nhưng không sửa ở đây.";
    bodyNode.appendChild(packNote);

    const renderDirtyBanner = () => {
      dirtyHost.replaceChildren();
      if (isDirty) {
        const dMsg =
          typeof _uiGetMessage === "function"
            ? _uiGetMessage("w_pack_dirty")
            : {
                title: "Chương có thay đổi chưa lưu, gói dưới đây chưa gồm phần đó.",
                body: "Bấm Lưu trước nếu muốn xem đúng bản sẽ gửi.",
              };
        const box = document.createElement("div");
        box.className = "msg warn ai-mb-12";
        if (typeof _uiCreateIcon === "function") {
          box.appendChild(_uiCreateIcon("i-warn", "ic"));
        }
        const inner = document.createElement("div");
        const t = document.createElement("div");
        t.className = "msg-t";
        t.textContent = dMsg.title;
        inner.appendChild(t);
        if (dMsg.body) inner.appendChild(document.createTextNode(dMsg.body));
        box.appendChild(inner);
        dirtyHost.appendChild(box);
      }
    };

    const loadAndRenderPack = async () => {
      renderDirtyBanner();
      const sk = document.createElement("div");
      sk.className = "skeleton sk-line ai-sk-120";
      contentHost.replaceChildren(sk);

      let pack;
      try {
        pack = await callApi(
          `/api/chapters/${chapterId}/context_pack?role=${encodeURIComponent(currentRole)}`,
          { silentError: true }
        );
      } catch (err) {
        const errCode = String((err && err.code) || "");
        const errBox = document.createElement("div");
        errBox.className = "msg err";
        if (typeof _uiCreateIcon === "function") {
          errBox.appendChild(_uiCreateIcon("i-warn", "ic"));
        }
        const inner = document.createElement("div");
        if (errCode === "w_pack_need_outline" || (err && err.status === 409 && (currentRole === "brief" || currentRole === "draft"))) {
          const needMsg =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("w_pack_need_outline")
              : {
                  title: "Chương chưa có dàn ý được duyệt.",
                  body: "Bước Chuẩn bị cảnh và Viết chương dựng gói từ dàn ý đã duyệt. Lập và duyệt dàn ý trước.",
                };
          const t = document.createElement("div");
          t.className = "msg-t";
          t.textContent = needMsg.title;
          inner.appendChild(t);
          if (needMsg.body) inner.appendChild(document.createTextNode(needMsg.body));
        } else {
          const failMsg =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("w_pack_failed")
              : {
                  title: "Chưa dựng được gói cho bước này.",
                  body: "Thử lại; nếu vẫn lỗi, kiểm tra cửa sổ chạy app còn mở không.",
                  button: "Thử lại",
                };
          const t = document.createElement("div");
          t.className = "msg-t";
          t.textContent = failMsg.title;
          inner.appendChild(t);
          if (failMsg.body) {
            const b = document.createElement("div");
            b.textContent = failMsg.body;
            inner.appendChild(b);
          }
          const retryBtn = document.createElement("button");
          retryBtn.type = "button";
          retryBtn.className = "btn btn-sm ai-mt-8";
          retryBtn.textContent = failMsg.button || "Thử lại";
          retryBtn.addEventListener("click", () => loadAndRenderPack());
          inner.appendChild(retryBtn);
        }
        errBox.appendChild(inner);
        contentHost.replaceChildren(errBox);
        return;
      }

      contentHost.replaceChildren();
      const totalChars = Number(pack.total_chars || 0);
      const budgetChars = Math.max(1, Number(pack.budget_chars || 1));
      const sections = Array.isArray(pack.sections) ? pack.sections : [];
      const cutCount = sections.filter(
        (s) => s && (s.status === "trimmed" || s.truncated)
      ).length;

      const sumRow = document.createElement("div");
      sumRow.className = "pack-sum";
      const totalB = document.createElement("b");
      totalB.textContent = _formatThousandDotsVi(totalChars);
      const capSpan = document.createElement("span");
      capSpan.className = "muted";
      capSpan.textContent = `trong ${_formatThousandDotsVi(budgetChars)} ký tự`;
      sumRow.appendChild(totalB);
      sumRow.appendChild(capSpan);
      if (typeof _uiCreateInfoButton === "function") {
        sumRow.appendChild(_uiCreateInfoButton("ed_pack_cap", "Trần ký tự"));
      }
      const sp = document.createElement("span");
      sp.className = "spacer";
      sumRow.appendChild(sp);
      if (cutCount > 0) {
        const cutSpan = document.createElement("span");
        cutSpan.className = "muted ai-pack-cut-label";
        cutSpan.textContent =
          typeof _uiGetMessage === "function"
            ? _uiGetMessage("w_pack_cut_count", { k: cutCount }).title
            : `${cutCount} phần bị cắt bớt`;
        sumRow.appendChild(cutSpan);
      }
      contentHost.appendChild(sumRow);

      const bar = document.createElement("progress");
      bar.className = "pack-progress";
      bar.setAttribute("aria-hidden", "true");
      const pct = Math.min(100, Math.round((totalChars / budgetChars) * 100));
      bar.setAttribute("max", "100");
      bar.setAttribute("value", String(pct));
      contentHost.appendChild(bar);

      if (pack.over_budget === true) {
        const overBox = document.createElement("div");
        overBox.className = "msg warn ai-mb-12";
        if (typeof _uiCreateIcon === "function") {
          overBox.appendChild(_uiCreateIcon("i-warn", "ic"));
        }
        const inner = document.createElement("div");
        inner.textContent =
          typeof _uiGetMessage === "function"
            ? _uiGetMessage("w_pack_over").title
            : "Vượt trần: vẫn gửi trọn chương.";
        overBox.appendChild(inner);
        contentHost.appendChild(overBox);
      }

      const srows = document.createElement("div");
      srows.className = "srows";
      for (const sec of sections) {
        const secChars = Number(sec.chars || 0);
        const secText = typeof sec.text === "string" ? sec.text : "";
        const secStatus = String(sec.status || (secChars > 0 ? "sent" : "dropped"));
        const secDropped = Number(
          sec.dropped_count !== undefined ? sec.dropped_count : sec.dropped_items || 0
        );
        const secLabel =
          sec.label ||
          _CONTEXT_PACK_SECTION_LABELS[sec.section] ||
          sec.section ||
          "Phần gói";
        const isEmpty = secChars === 0 && secStatus !== "trimmed" && !(secStatus === "dropped" && secDropped > 0);
        const isDisabledFold = secChars === 0;

        const rowEl = document.createElement("div");
        rowEl.className = "srow";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "srow-h";
        btn.setAttribute("aria-expanded", "false");
        if (isDisabledFold) {
          btn.disabled = true;
          btn.classList.add("ai-pack-srow-empty");
          btn.appendChild(document.createElement("span")).className = "chev";
        } else if (typeof _uiCreateIcon === "function") {
          btn.appendChild(_uiCreateIcon("i-chev", "ic ic-sm chev"));
        }
        const tSpan = document.createElement("span");
        tSpan.className = "srow-t";
        tSpan.textContent = secLabel;
        btn.appendChild(tSpan);

        const xSpan = document.createElement("span");
        xSpan.className = "srow-x mono-num ai-pack-chars";
        xSpan.textContent = secChars > 0 ? `${_formatThousandDotsVi(secChars)} ký tự` : "";
        btn.appendChild(xSpan);

        const rSpan = document.createElement("span");
        rSpan.className = "srow-r";
        let tagText = "";
        if (isEmpty) {
          tagText =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("w_pack_empty").title
              : "Trống";
        } else if (secStatus === "trimmed") {
          tagText =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("w_pack_cut", { k: secDropped }).title
              : `Bị cắt bớt, bỏ ${secDropped} mục`;
        } else if (secStatus === "dropped") {
          tagText =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("w_pack_dropped", { k: secDropped }).title
              : `Bị bỏ, ${secDropped} mục`;
        } else if (sec.required) {
          tagText =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("w_pack_need").title
              : "Bắt buộc";
        }
        if (tagText) {
          const tag = document.createElement("span");
          const isCutOrDrop = secStatus === "trimmed" || (secStatus === "dropped" && !isEmpty);
          tag.className = isCutOrDrop ? "tag context-pack-status-muted" : "tag";
          tag.textContent = tagText;
          rSpan.appendChild(tag);
        }
        btn.appendChild(rSpan);

        const body = document.createElement("div");
        body.className = "srow-b";
        const pre = document.createElement("div");
        pre.className = "pack-text";
        pre.textContent = secText;
        body.appendChild(pre);

        if (!isDisabledFold) {
          btn.addEventListener("click", () => {
            const open = !rowEl.classList.contains("is-open");
            rowEl.classList.toggle("is-open", open);
            btn.setAttribute("aria-expanded", open ? "true" : "false");
          });
        }
        rowEl.appendChild(btn);
        rowEl.appendChild(body);
        srows.appendChild(rowEl);
      }
      contentHost.appendChild(srows);
    };

    if (typeof _uiOpenDrawer === "function") {
      _uiOpenDrawer({
        subtitle: `Chương ${chapter.number || ""}`,
        infoKey: "ed_pack",
        title: "AI sẽ nhận gì",
        bodyNode,
        trigger: triggerBtn || cpOpenBtn,
        hideFooter: true,
      });
    }
    await loadAndRenderPack();
  };

  cpOpenBtn.addEventListener("click", () => {
    const selectedRole = cpRoleSelect.value || "draft";
    openContextPackDrawer(selectedRole, cpOpenBtn);
  });

  const refreshHistoryDrawer = async (_shouldFocusClose = false, triggerBtn = null) => {
    if (!historyOpen) {
      if (typeof _uiCloseDrawer === "function") _uiCloseDrawer(false);
      return;
    }
    let versions = [];
    try {
      versions = await callApi(`/api/chapters/${chapterId}/chapter_versions`);
    } catch (_e) {
      historyOpen = false;
      return;
    }
    const verList = Array.isArray(versions) ? versions : [];
    const byId = new Map();
    for (const v of verList) byId.set(Number(v.id), v);
    const reversed = verList.slice().reverse();

    const bodyRoot = document.createElement("div");
    bodyRoot.className = "ver";

    if (reversed.length === 0) {
      const emptyMsg = document.createElement("p");
      emptyMsg.className = "muted";
      emptyMsg.textContent =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("w_ver_empty").title
          : "Chưa có phiên bản nào được lưu.";
      bodyRoot.appendChild(emptyMsg);
      if (typeof _uiOpenDrawer === "function") {
        _uiOpenDrawer({
          title: "Phiên bản của chương",
          subtitle: `Chương ${chapter.number} · ${chapter.title || ""}`,
          className: "wide",
          hideFooter: true,
          trigger: triggerBtn || moreMenuBtn,
          bodyNode: bodyRoot,
          onClose: () => {
            historyOpen = false;
          },
        });
      }
      return;
    }

    const listEl = document.createElement("div");
    listEl.className = "ver-list";
    listEl.setAttribute("role", "list");
    const viewEl = document.createElement("div");
    viewEl.className = "ver-view";

    const loadVersionPreview = async (verItem) => {
      selectedVersionId = verItem.id;
      listEl.querySelectorAll(".ver-row").forEach((btn) => {
        btn.setAttribute(
          "aria-current",
          Number(btn.dataset.versionId) === Number(selectedVersionId) ? "true" : "false"
        );
      });
      viewEl.replaceChildren();
      let fullVer;
      try {
        fullVer = await callApi(`/api/chapters/${chapterId}/chapter_versions/${verItem.id}`);
      } catch (_e) {
        return;
      }
      const verTime = formatDateTimeVi(fullVer.created_at);
      const srcLabel = _formatVersionSourceLabel(fullVer, byId);
      const isCur = Number(fullVer.id) === Number(currentVersionId);

      const topRow = document.createElement("div");
      topRow.className = "ver-head";
      const metaBox = document.createElement("div");
      metaBox.className = "ver-meta";
      const titleDiv = document.createElement("div");
      titleDiv.className = "ver-title";
      titleDiv.textContent = `Bản lúc ${verTime}`;
      const subDiv = document.createElement("div");
      subDiv.className = "muted ver-sub";
      subDiv.textContent = `${srcLabel} · ${_uiFmtInt(countWordsVi(fullVer.content || ""))} chữ`;
      metaBox.appendChild(titleDiv);
      metaBox.appendChild(subDiv);
      topRow.appendChild(metaBox);

      if (isCur) {
        const curTag = document.createElement("span");
        curTag.className = "tag";
        curTag.textContent =
          typeof _uiGetMessage === "function"
            ? _uiGetMessage("w_ver_current").title
            : "Đang dùng";
        topRow.appendChild(curTag);
      } else {
        const restoreBtn = document.createElement("button");
        restoreBtn.type = "button";
        restoreBtn.className = "btn btn-primary";
        restoreBtn.appendChild(_uiCreateIcon("i-undo", "ic ic-sm"));
        restoreBtn.appendChild(document.createTextNode("Khôi phục bản này"));
        restoreBtn.addEventListener("click", async () => {
          const verMsg =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage(
                  isDirty ? "w_ver_restore_dirty" : "w_ver_restore_confirm",
                  { time: verTime }
                )
              : {
                  title: `Khôi phục bản lúc ${verTime}?`,
                  body: isDirty
                    ? "Bạn đang có chữ chưa lưu trên tờ giấy; khôi phục sẽ làm mất phần đó."
                    : "Bản này thành bản đang dùng của chương.",
                  button: isDirty ? "Bỏ chữ chưa lưu và khôi phục" : "Khôi phục bản này",
                };
          const ok =
            typeof _uiConfirm === "function"
              ? await _uiConfirm({
                  title: verMsg.title,
                  body: verMsg.body,
                  confirmLabel: verMsg.button || "Khôi phục bản này",
                  cancelLabel: "Thôi",
                  danger: isDirty,
                  trigger: restoreBtn,
                })
              : false;
          if (!ok) return;
          restoreBtn.disabled = true;
          try {
            const restoredVer = await callApi(
              `/api/chapters/${chapterId}/chapter_versions/${verItem.id}/restore`,
              { method: "POST" }
            );
            setOpenVersion(restoredVer);
            _refineAnchorsByChapter.delete(Number(chapterId));
            _setPaperValue(currentContent);
            isDirty = false;
            dirtyStartedAt = null;
            storeDrafts();
            updateStatusDisplay(true);
            renderSafetyBanners();
            syncOutlineSummarizeBar();
            reloadChapterInfo();
            await reloadPaperMarks();
            const restoredBase =
              typeof _uiGetMessage === "function"
                ? _uiGetMessage("w_ver_restored", { time: verTime }).title
                : `Đã khôi phục bản lúc ${verTime}.`;
            if (chapter && chapter.middle_locked) {
              const midNotice =
                typeof _uiGetMessage === "function"
                  ? _uiGetMessage("w_middle_notice")
                  : {
                      title: "Chương này không phải chương mới nhất.",
                      body: "Sửa chữ ở đây không cập nhật sổ truyện. Muốn sổ đổi theo thì sửa ở màn của từng sổ.",
                    };
              showToast(`${restoredBase} ${midNotice.title}`);
              showMiddleNotice = true;
              renderSafetyBanners();
            } else {
              showToast(restoredVer.ledger_notice || restoredBase);
            }
            await refreshHistoryDrawer(false, triggerBtn);
          } catch (_err) {
            // Lỗi đã hiện qua toast
          } finally {
            restoreBtn.disabled = false;
          }
        });
        topRow.appendChild(restoreBtn);
      }

      const contentDiv = document.createElement("div");
      contentDiv.className = "ver-text";
      contentDiv.textContent = fullVer.content || "";

      viewEl.appendChild(topRow);
      viewEl.appendChild(contentDiv);
    };

    for (const ver of reversed) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ver-row";
      btn.setAttribute("role", "listitem");
      btn.dataset.versionId = String(ver.id);
      const isCur = Number(ver.id) === Number(currentVersionId);
      btn.setAttribute("aria-current", "false");
      const bEl = document.createElement("b");
      bEl.textContent = formatDateTimeVi(ver.created_at);
      const smEl = document.createElement("small");
      const srcLbl = _formatVersionSourceLabel(ver, byId);
      const curSuffix = isCur
        ? ` · ${typeof _uiGetMessage === "function" ? _uiGetMessage("w_ver_current").title : "Đang dùng"}`
        : "";
      smEl.textContent = `${srcLbl}${curSuffix}`;
      btn.appendChild(bEl);
      btn.appendChild(smEl);
      btn.addEventListener("click", () => {
        loadVersionPreview(ver);
      });
      listEl.appendChild(btn);
    }

    bodyRoot.appendChild(listEl);
    bodyRoot.appendChild(viewEl);

    if (typeof _uiOpenDrawer === "function") {
      _uiOpenDrawer({
        title: "Phiên bản của chương",
        subtitle: `Chương ${chapter.number} · ${chapter.title || ""}`,
        className: "wide",
        hideFooter: true,
        trigger: triggerBtn || moreMenuBtn,
        bodyNode: bodyRoot,
        onClose: () => {
          historyOpen = false;
        },
      });
    }

    const defaultPick =
      (selectedVersionId && reversed.find((v) => Number(v.id) === Number(selectedVersionId))) ||
      reversed[0];
    if (defaultPick) {
      await loadVersionPreview(defaultPick);
    }
  };

  const performSave = async (opts = {}) => {
    if (isSaving) {
      pendingFollowupSave = true;
      return false;
    }
    isSaving = true;
    saveBtn.disabled = true;
    const contentToSave = textarea.value;
    // Máy kiểm tính dòng trống vào dấu phân cách, dù ô trống vẫn còn trên giấy.
    const keysToSave = paraKeys.filter((_, i) => paperDoc.paras[i] !== "");
    if (!keysToSave.length) keysToSave.push(paraKeys[0]);
    updateStatusDisplay();
    const baseVerToSend =
      opts.overrideBaseVersionId !== undefined
        ? opts.overrideBaseVersionId
        : currentVersionId ?? null;
    try {
      const savedVer = await callApi(
        `/api/chapters/${chapterId}/chapter_versions`,
        {
          method: "POST",
          body: {
            content: contentToSave,
            base_chapter_version_id: baseVerToSend,
          },
          silentError: true,
        }
      );
      setOpenVersion(savedVer);
      savedContents.add(contentToSave);
      savedDoc = _splitPaperDocument(currentContent);
      savedKeys = keysToSave;
      _syncDirtyParas();
      isDirty = textarea.value !== currentContent;
      if (!isDirty) {
        dirtyStartedAt = null;
        dirtyParaIndices.clear();
      }
      paperInk.dry();
      pendingDrafts = pendingDrafts.filter((d) => d.content !== contentToSave);
      // Chữ gõ thêm trong lúc lưu vẫn là chữ chưa lưu
      storeDrafts((d) => d.content === contentToSave);
      await _reloadFindingsAndRefine({ afterManualSave: true });
      renderSafetyBanners();
      syncOutlineSummarizeBar();
      redrawPaper();
      _renderSideContext();
      if (!opts.quietSuccessToast) {
        if (opts.customToast) {
          showToast(opts.customToast);
        } else if (chapter && chapter.middle_locked) {
          showToast(
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("w_saved_middle").title
              : "Đã lưu. Chương này không phải chương mới nhất, nên sổ truyện không đổi theo."
          );
        } else if (savedVer.ledger_notice) {
          showToast(savedVer.ledger_notice);
        }
      }
      if (historyOpen) {
        await refreshHistoryDrawer();
      }
      return true;
    } catch (e) {
      saveErrorState = true;
      const errCode = (e && e.data && e.data.code) || (e && e.code) || "";
      if (errCode === "sf_conflict") {
        const svId = e && e.data ? e.data.current_chapter_version_id : null;
        let serverVer = null;
        if (svId !== null && svId !== undefined) {
          try {
            serverVer = await callApi(
              `/api/chapters/${chapterId}/chapter_versions/${svId}`,
              { silentError: true }
            );
          } catch (_verErr) {
            serverVer = null;
          }
        }
        if (!serverVer) {
          serverVer = {
            id: svId,
            content: "",
            source: "manual",
            created_at: new Date().toISOString(),
          };
        }
        conflictState = { serverVer };
        updateStatusDisplay();
        renderSafetyBanners();
        return false;
      }
      updateStatusDisplay();
      showSaveError(e);
      return false;
    } finally {
      isSaving = false;
      saveBtn.disabled = false;
      updateStatusDisplay(!saveErrorState);
      reloadChapterInfo(false);
      if (pendingFollowupSave && !isStaleLoad() && textarea.value !== currentContent && !conflictState) {
        pendingFollowupSave = false;
        performSave({ isAutosave: true, quietSuccessToast: true });
      } else {
        pendingFollowupSave = false;
      }
    }
  };

  saveBtn.addEventListener("click", () => {
    saveAll();
  });

  historyBtn.addEventListener("click", () => {
    if (historyOpen) {
      closeHistoryDrawer(true);
      return;
    }
    if (contextPackOpen) {
      closeContextPackDrawer(false);
    }
    historyOpen = true;
    refreshHistoryDrawer(true);
  });

  // ==================== 5.2–5.8: TỜ GIẤY ĐOẠN, TÌM/THAY, THANH NỔI, PHÁT HIỆN, SỬA VĂN ====================
  const _syncRefineAnchor = () => {
    const chKey = Number(chapterId);
    const rv = refineViewData;
    const curVer = rv && rv.current_chapter_version;
    if (curVer && (curVer.source === "ai_refine" || curVer.source === "ai_patch") && rv.diff) {
      const items = _extractRefineChangedItems(rv);
      if (items.length > 0) {
        _refineAnchorsByChapter.set(chKey, {
          refineVersionId: curVer.id,
          prevVersionId: rv.previous_chapter_version ? rv.previous_chapter_version.id : null,
          items,
        });
      } else {
        _refineAnchorsByChapter.delete(chKey);
      }
      return;
    }
    if (curVer && curVer.source !== "manual") {
      _refineAnchorsByChapter.delete(chKey);
    }
  };
  _syncRefineAnchor();

  async function _reloadFindingsAndRefine(opts = {}) {
    try {
      const [fRes, rRes] = await Promise.all([
        callApi(`/api/chapters/${chapterId}/findings?status=open`, { silentError: true }).catch(() => null),
        opts.afterManualSave
          ? Promise.resolve(refineViewData)
          : callApi(`/api/chapters/${chapterId}/refine_view`, { silentError: true }).catch(() => null),
      ]);
      if (isStaleLoad()) return;
      if (Array.isArray(fRes)) {
        openFindings = fRes;
      }
      if (!opts.afterManualSave && rRes && typeof rRes === "object") {
        refineViewData = rRes;
        _syncRefineAnchor();
      }
    } catch (_e) {
      // Bỏ qua lỗi nền
    }
  }

  // Trang vừa đổi sang bản khác: lấy lại chỗ cần xem và dấu sửa văn của đúng bản ấy
  const reloadPaperMarks = async () => {
    await _reloadFindingsAndRefine();
    if (isStaleLoad()) return;
    activeIssueId = null;
    redrawPaper();
    _renderSideContext();
  };

  // Bộ gõ đang ghép dở một tiếng mà thay cả đoạn thì tiếng ấy bị gõ vào hai lần: chờ ghép xong mới vẽ
  let isComposing = false;
  let isRedrawWaiting = false;
  parasHost.addEventListener("compositionstart", () => {
    isComposing = true;
  });
  parasHost.addEventListener("compositionend", () => {
    isComposing = false;
    setTimeout(() => {
      if (isRedrawWaiting && !isStaleLoad()) redrawPaper();
    }, 0);
  });

  // Vẽ lại giấy trong lúc tác giả có thể đang gõ: con trỏ ở nguyên chỗ cũ
  const redrawPaper = () => {
    isRedrawWaiting = isComposing;
    if (isComposing) return;
    const row = Array.from(parasHost.children).find((r) => r.contains(document.activeElement));
    const pEl = row ? row.querySelector("[contenteditable]") : null;
    if (pEl) _renderPaperParagraphs(Number(row.getAttribute("data-para-index")), _getCaretOffsetInPara(pEl));
    else _renderPaperParagraphs();
  };

  const _getActiveRefineMatches = () => {
    const anchor = _refineAnchorsByChapter.get(Number(chapterId));
    if (!anchor || !Array.isArray(anchor.items) || anchor.items.length === 0) {
      return [];
    }
    const matches = [];
    paperDoc.paras.forEach((pText, idx) => {
      if (dirtyParaIndices.has(idx)) return;
      const hit = anchor.items.find((it) => it.newText === pText && it.oldText !== pText);
      if (hit) {
        matches.push({ paraIdx: idx, paraNum: idx + 1, oldText: hit.oldText, newText: hit.newText });
      }
    });
    return matches;
  };

  const _getFindingsByParagraph = () => {
    const map = new Map();
    if (!Array.isArray(openFindings) || openFindings.length === 0) return map;
    const offsets = savedDoc.offsets;
    const rows = new Map(paraKeys.map((key, i) => [key, i]));
    for (const f of openFindings) {
      if (!f || (f.status && f.status !== "open")) continue;
      // Bước sửa văn đã tự sửa rồi thì không còn là chỗ cần xem, như ở trang Kiểm tra
      if (_isAutoFixedNoteFinding(f)) continue;
      const pos = f.utf16_start ?? f.start_offset;
      if (!Number.isInteger(pos) || pos < 0) {
        if (!map.has(null)) map.set(null, []);
        map.get(null).push(f);
        continue;
      }
      let targetIdx = 0;
      for (let i = 0; i < offsets.length; i += 1) {
        if (pos >= offsets[i].utf16Start && pos <= offsets[i].utf16End) {
          targetIdx = i;
          break;
        }
        if (offsets[i].utf16Start > pos) {
          targetIdx = Math.max(0, i - 1);
          break;
        }
        targetIdx = i;
      }
      targetIdx = rows.get(savedKeys[targetIdx]);
      if (targetIdx === undefined) continue;
      if (dirtyParaIndices.has(targetIdx)) continue;
      if (!map.has(targetIdx)) map.set(targetIdx, []);
      map.get(targetIdx).push(f);
    }
    return map;
  };

  const _severityRank = (sev) => (sev === "block" ? 3 : sev === "observe" ? 2 : 1);
  const _severityLabel = (sev) =>
    sev === "block" ? "Ưu tiên sửa" : sev === "observe" ? "Nên xem" : "Gợi ý";

  const _cleanFindingText = (raw) => {
    let s = String(raw || "");
    if (typeof _replaceCharacterIdsWithNames === "function") {
      s = _replaceCharacterIdsWithNames(s, bookCharacters);
    }
    return s;
  };

  const _scheduleAutosave = () => {
    if (_activeAutosaveTimer !== null) {
      clearTimeout(_activeAutosaveTimer);
      _activeAutosaveTimer = null;
    }
    _activeAutosaveTimer = setTimeout(() => {
      _activeAutosaveTimer = null;
      if (isStaleLoad() || conflictState || paperReadOnly) return;
      if (_getPaperValue() !== currentContent) {
        performSave({ isAutosave: true, quietSuccessToast: true });
      }
    }, _EDITOR_AUTOSAVE_MS);
  };

  const _notifyPaperEdited = (paraIdx = null, prevSnapshot = null, index = paraIdx, offset = 0) => {
    if (prevSnapshot !== null) {
      undoStack.push({ state: prevSnapshot, index, offset });
      if (undoStack.length > 80) undoStack.shift();
      redoStack.length = 0;
      if (prevSnapshot.keys.length !== paraKeys.length || paraIdx === null) _syncDirtyParas();
    }
    if (paraIdx !== null && paraIdx >= 0) {
      dirtyParaIndices.add(paraIdx);
    }
    const curVal = _getPaperValue();
    isDirty = curVal !== currentContent;
    if (isDirty && !dirtyStartedAt) {
      dirtyStartedAt = new Date().toISOString();
    } else if (!isDirty) {
      dirtyStartedAt = null;
      dirtyParaIndices.clear();
      if (savedKeys.length === paperDoc.paras.length) paraKeys = savedKeys.slice();
    }
    if (saveErrorState) saveErrorState = false;
    updateStatusDisplay();
    if (pendingDrafts.length) renderDraftMarks();
    paperInk.touch();
    syncBlankSketch();
    if (isFocusMode()) shell.classList.add("is-typing");

    scheduleStoreDrafts();
    _scheduleAutosave();
  };

  /** Chỗ máy thấy nằm từ đâu tới đâu trong đoạn; đoạn chưa sửa nên vẫn khớp bản đã lưu. */
  const _getFlaggedRange = (finding, paraIdx) => {
    const saved = savedDoc.offsets[savedKeys.indexOf(paraKeys[paraIdx])];
    if (!saved || !Number.isInteger(finding.utf16_start) || !Number.isInteger(finding.utf16_end)) return null;
    const start = Math.max(0, finding.utf16_start - saved.utf16Start);
    const end = Math.min(paperDoc.paras[paraIdx].length, finding.utf16_end - saved.utf16Start);
    return end > start ? { start, end } : null;
  };

  const _appendHighlightedText = (pEl, text, paraIdx, hitCounterRef, flagged = null) => {
    if (!findState.open || !findState.query) {
      if (flagged) {
        const mk = document.createElement("mark");
        mk.className = "flagged";
        mk.textContent = text.slice(flagged.start, flagged.end);
        pEl.appendChild(document.createTextNode(text.slice(0, flagged.start)));
        pEl.appendChild(mk);
        pEl.appendChild(document.createTextNode(text.slice(flagged.end)));
        return;
      }
      pEl.textContent = text;
      return;
    }
    const q = findState.query;
    let pos = 0;
    let idx = text.indexOf(q, pos);
    if (idx < 0) {
      pEl.textContent = text;
      return;
    }
    while (idx >= 0) {
      if (idx > pos) {
        pEl.appendChild(document.createTextNode(text.slice(pos, idx)));
      }
      const mk = document.createElement("mark");
      const hitIdx = hitCounterRef.count;
      hitCounterRef.count += 1;
      mk.className = hitIdx === findState.cur ? "hit cur" : "hit";
      mk.setAttribute("data-hit", `${paraIdx}-${hitIdx}`);
      mk.textContent = q;
      pEl.appendChild(mk);
      pos = idx + q.length;
      idx = text.indexOf(q, pos);
    }
    if (pos < text.length) {
      pEl.appendChild(document.createTextNode(text.slice(pos)));
    }
  };

  const _updateFindHitsSummary = (shouldScroll = false) => {
    const hitsEl = findbarHost.querySelector("#fhits");
    if (!hitsEl) return;
    const allHits = parasHost.querySelectorAll("mark.hit");
    if (!findState.query) {
      hitsEl.textContent = "";
      return;
    }
    if (allHits.length === 0) {
      hitsEl.textContent =
        typeof _uiGetMessage === "function" ? _uiGetMessage("w_find_none").title : "Không thấy";
      return;
    }
    if (findState.cur >= allHits.length) findState.cur = allHits.length - 1;
    if (findState.cur < 0) findState.cur = 0;
    allHits.forEach((m, i) => m.classList.toggle("cur", i === findState.cur));
    hitsEl.textContent =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("w_find_hits", { i: findState.cur + 1, k: allHits.length }).title
        : `${findState.cur + 1} trong ${allHits.length} chỗ`;
    const curMark = allHits[findState.cur];
    if (shouldScroll && curMark && typeof curMark.scrollIntoView === "function") {
      curMark.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  };

  const _setCaretInPara = (paraIdx, offset) => {
    const pEl = parasHost.querySelector(`p.para-p[data-para-index="${paraIdx}"]`);
    if (!pEl) return;
    if (typeof pEl.focus === "function") pEl.focus({ preventScroll: true });
    if (typeof document === "undefined" || typeof document.createRange !== "function" || typeof window.getSelection !== "function") {
      return;
    }
    const sel = window.getSelection();
    if (!sel) return;
    const range = document.createRange();
    let target = pEl.firstChild;
    let remaining = Math.max(0, offset);
    if (typeof document.createTreeWalker === "function") {
      const walker = document.createTreeWalker(pEl, NodeFilter.SHOW_TEXT);
      target = walker.nextNode();
      while (target && remaining > target.length) {
        const next = walker.nextNode();
        if (!next) break;
        remaining -= target.length;
        target = next;
      }
    }
    if (target && target.nodeType === 3) {
      range.setStart(target, Math.min(remaining, target.textContent.length));
      range.collapse(true);
    } else {
      range.setStart(pEl, 0);
      range.collapse(true);
    }
    sel.removeAllRanges();
    sel.addRange(range);
  };

  const _getCaretOffsetInPara = (pEl) => {
    if (typeof window.getSelection !== "function") return (pEl.textContent || "").length;
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return (pEl.textContent || "").length;
    const range = sel.getRangeAt(0);
    if (!pEl.contains(range.startContainer)) return 0;
    const pre = range.cloneRange();
    pre.selectNodeContents(pEl);
    pre.setEnd(range.startContainer, range.startOffset);
    return pre.toString().length;
  };

  const _getSelectedRangeInPara = (pEl) => {
    if (typeof window.getSelection !== "function") return { start: 0, end: 0 };
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return { start: 0, end: 0 };
    const range = sel.getRangeAt(0);
    if (!pEl.contains(range.startContainer)) return { start: 0, end: 0 };
    const preStart = range.cloneRange();
    preStart.selectNodeContents(pEl);
    preStart.setEnd(range.startContainer, range.startOffset);
    const start = preStart.toString().length;
    const end = start + range.toString().length;
    return { start, end };
  };

  const _scrollToPara = (paraNum) => {
    parasHost
      .querySelector(`#para-${paraNum}`)
      ?.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  // Các đoạn của tờ giấy theo vị trí ký tự (đếm như máy chủ: một ký tự ngoài BMP là một)
  const _getPaperRows = () => {
    const text = _getPaperValue();
    let chars = 0;
    let done = 0;
    const toChars = (utf16) => {
      chars += Array.from(text.slice(done, utf16)).length;
      done = utf16;
      return chars;
    };
    return _splitPaperDocument(text).offsets.map((o, i) => ({
      el: parasHost.querySelector(`#para-${i + 1}`),
      start: toChars(o.utf16Start),
      end: toChars(o.utf16End),
    }));
  };
  getPlaceForReading = () => {
    const at = _getPlaceInView(_getPaperRows(), stickyTop);
    if (at === null) return { at };
    // Đi mà không lưu thì trang đọc hiện bản đã lưu: chỗ nằm sau phần vừa sửa phải dời theo độ dài chữ đã đổi
    const now = Array.from(_getPaperValue());
    const saved = Array.from(currentContent);
    const isBeforeEdit = now.slice(0, at).join("") === saved.slice(0, at).join("");
    return { at, savedAt: isBeforeEdit ? at : Math.max(0, at + saved.length - now.length) };
  };

  _editorState.getPlace = () => ({
    ...getPlaceForReading(),
    versionId: isDirty ? null : currentVersionId,
    width: window.innerWidth,
    side: sideOpen ? sideCtx : "",
    autoSideKey,
  });

  const _toggleOldPara = (i) => {
    const key = paraKeys[i];
    if (!shownOldKeys.delete(key)) shownOldKeys.add(key);
    _renderPaperParagraphs();
    parasHost.querySelector(`#para-${i + 1} .para-bar`)?.focus({ preventScroll: true });
  };

  // Trả một đoạn về bản trước khi sửa văn rồi lưu ngay; đoạn sửa văn vừa thêm mới thì bỏ cả đoạn
  const _revertPara = async (i, match) => {
    const key = paraKeys[i];
    const isAdded = match.oldText === "";
    let removedSep = "\n\n";
    const before = _snapshot(i, 0);
    if (isAdded) {
      paperDoc.paras.splice(i, 1);
      paraKeys.splice(i, 1);
      removedSep = paperDoc.seps.splice(Math.min(i, paperDoc.seps.length - 1), 1)[0];
    } else {
      paperDoc.paras[i] = match.oldText;
    }
    shownOldKeys.delete(key);
    _notifyPaperEdited(null, before, i, 0);
    // Vẽ lại trước khi lưu: lưu hỏng thì giấy vẫn hiện đúng chữ đang giữ
    _renderPaperParagraphs();
    const isQueued = isSaving;
    const ok = await performSave({ quietSuccessToast: true });
    if (isStaleLoad() || (!ok && !isQueued)) return;
    const msg = _uiGetMessage("w_para_reverted", { p: i + 1 });
    const isLast = _getActiveRefineMatches().length === 0;
    showToast(isLast ? `${msg.title} ${_uiGetMessage("w_refined_all_back").title}` : msg.title, {
      undoLabel: msg.button,
      onUndo: async () => {
        if (isStaleLoad()) return;
        const now = isAdded ? Math.min(i, paperDoc.paras.length) : paraKeys.indexOf(key);
        if (now < 0) return;
        const beforeUndo = _snapshot(now, 0);
        if (isAdded) {
          paperDoc.paras.splice(now, 0, match.newText);
          paraKeys.splice(now, 0, key);
          paperDoc.seps.splice(Math.min(now, paperDoc.seps.length), 0, removedSep);
        } else {
          paperDoc.paras[now] = match.newText;
        }
        _notifyPaperEdited(null, beforeUndo, now, 0);
        _renderPaperParagraphs();
        await performSave({ quietSuccessToast: true });
      },
    });
  };

  // Một dòng ở đầu tờ giấy nói chung cho mọi đoạn, cũng là lối vào hai danh sách ở cột bên
  function _renderPaperMarks(refinedCount, findingsByPara) {
    const items = [];
    const addButton = (iconClass, count, label, ctx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      const mark = document.createElement("i");
      mark.className = iconClass;
      mark.textContent = count;
      const words = document.createElement("span");
      words.textContent = label;
      btn.replaceChildren(mark, words);
      btn.addEventListener("click", () => _switchSideContext(ctx));
      items.push(btn);
    };
    const unresolved = openFindings.find((f) => _isRefineUnresolvedFinding(f));
    if (isRefining) {
      const line = document.createElement("span");
      line.setAttribute("role", "status");
      line.textContent = _uiGetMessage("ed_refining").title;
      items.push(line);
    } else if (unresolved) {
      const failMsg = _uiGetMessage("kt_refine_failed", { n: chapter.number });
      const line = document.createElement("span");
      line.appendChild(document.createTextNode(`${failMsg.title} `));
      if (!getRefineLock()) {
        const again = document.createElement("button");
        again.type = "button";
        again.className = "link";
        again.textContent = failMsg.button;
        again.addEventListener("click", () => openRefineDialog(again));
        line.appendChild(again);
      }
      items.push(line);
    }
    if (refinedCount > 0) {
      addButton("mark-bar", "", _uiGetMessage("ed_refined_count", { k: refinedCount }).title, "suavan");
    }
    let findingCount = 0;
    findingsByPara.forEach((list) => {
      findingCount += list.length;
    });
    if (findingCount > 0) {
      addButton("mark-ring", String(findingCount), _uiGetMessage("ed_findings_count", { k: "" }).title.trim(), "kiem");
    }
    paperMarks.replaceChildren(...items);
    paperMarks.hidden = items.length === 0;
  }

  const _toInkMarks = (matches) =>
    matches.map((m) => ({
      key: paraKeys[m.paraIdx],
      before: m.oldText,
      after: m.newText,
      spans: _inkCompareWords(m.oldText, m.newText).added,
    }));

  function _renderPaperParagraphs(focusParaIdx = undefined, caretOffset = undefined) {
    const findingsByPara = _getFindingsByParagraph();
    const refineMatches = _getActiveRefineMatches();
    const refineByPara = new Map();
    for (const rm of refineMatches) refineByPara.set(rm.paraIdx, rm);
    const hitCounterRef = { count: 0 };
    const placeholderText =
      typeof _uiGetMessage === "function"
        ? _uiGetMessage("w_body_empty").title
        : "Bắt đầu viết chữ của chương tại đây…";

    _renderPaperMarks(refineMatches.length, findingsByPara);
    const draftChgSet = new Set();
    if (pendingDrafts.length && typeof _uiDiffParagraphs === "function") {
      const leftP = _splitPaperDocument(_getPaperValue()).paras;
      const rightP = _splitPaperDocument(pendingDrafts[0].content).paras;
      const diffOps = _uiDiffParagraphs(leftP, rightP);
      for (const op of diffOps) {
        if ((op.type === "replace" || op.type === "delete") && typeof op.leftIndex === "number") {
          draftChgSet.add(op.leftIndex);
        }
      }
    }

    parasHost.replaceChildren();
    isComposing = false;
    const total = paperDoc.paras.length;
    for (let i = 0; i < total; i += 1) {
      const pText = paperDoc.paras[i];
      const paraNum = i + 1;
      const row = document.createElement("div");
      const pFindings = findingsByPara.get(i) || [];
      const topFinding =
        pFindings.length > 0
          ? pFindings.slice().sort((a, b) => _severityRank(b.severity) - _severityRank(a.severity))[0]
          : null;
      const isTargeted =
        sideCtx === "kiem" && activeIssueId && pFindings.some((f) => Number(f.id) === Number(activeIssueId));
      const rMatch = refineByPara.get(i) || null;
      row.className = `para${isTargeted ? " is-target" : ""}${draftChgSet.has(i) ? " is-chg" : ""}`;
      row.id = `para-${paraNum}`;
      row.setAttribute("data-para-index", String(i));

      // Số đoạn khoanh lại là chỗ máy thấy; mức "Ưu tiên sửa" tô đặc
      const pn = document.createElement("span");
      pn.className = "pn";
      if (topFinding) {
        const dotBtn = document.createElement("button");
        dotBtn.type = "button";
        const sev = topFinding.severity === "block" || topFinding.severity === "observe" ? topFinding.severity : "suggest";
        const isNew = seenFindings !== null && !seenFindings.has(_signFinding(topFinding));
        dotBtn.className = `pd ${sev}${isNew ? " is-new" : ""}`;
        dotBtn.textContent = String(paraNum);
        const fTitle = _resolveFindingGroup(topFinding).label;
        dotBtn.title = `${_severityLabel(sev)}: ${fTitle}`;
        dotBtn.setAttribute("aria-label", `${_severityLabel(sev)} ở đoạn ${paraNum}: ${fTitle}`);
        dotBtn.addEventListener("click", () => {
          activeIssueId = topFinding.id;
          _switchSideContext("kiem");
          sideCtxSec.querySelector(".issue-card .btn")?.focus({ preventScroll: true });
        });
        pn.classList.add("has-pd");
        pn.appendChild(dotBtn);
      } else {
        pn.textContent = String(paraNum);
      }
      row.appendChild(pn);

      const isShowingOld = Boolean(rMatch) && shownOldKeys.has(paraKeys[i]);
      if (rMatch) {
        const bar = document.createElement("button");
        bar.type = "button";
        bar.className = "para-bar";
        bar.title = _uiGetMessage("ed_refined_mark").title;
        bar.setAttribute("aria-label", `Đoạn ${paraNum} vừa được sửa văn, xem đoạn cũ`);
        bar.setAttribute("aria-expanded", isShowingOld ? "true" : "false");
        bar.addEventListener("click", () => _toggleOldPara(i));
        row.appendChild(bar);
      }

      const pEl = document.createElement("p");
      pEl.className = `para-p${paperDoc.isEmptyDoc && !pText ? " is-empty" : ""}`;
      pEl.setAttribute("contenteditable", paperReadOnly ? "false" : "true");
      pEl.setAttribute("spellcheck", "false");
      pEl.setAttribute("data-para-index", String(i));
      pEl.setAttribute("data-n", String(paraNum));
      if (paperDoc.isEmptyDoc && i === 0 && !pText) {
        pEl.setAttribute("data-placeholder", placeholderText);
      }
      const activeFinding = isTargeted ? pFindings.find((f) => Number(f.id) === Number(activeIssueId)) : null;
      _appendHighlightedText(pEl, pText, i, hitCounterRef, activeFinding && _getFlaggedRange(activeFinding, i));

      let beforeInputOffset = null;
      pEl.addEventListener("beforeinput", () => {
        beforeInputOffset = _getCaretOffsetInPara(pEl);
      });
      pEl.addEventListener("input", () => {
        if (paperReadOnly) return;
        const nextText = pEl.textContent || "";
        const offset = _getCaretOffsetInPara(pEl);
        const prev = _snapshot(i, beforeInputOffset ?? Math.max(0, offset + paperDoc.paras[i].length - nextText.length));
        beforeInputOffset = null;
        paperDoc.paras[i] = nextText;
        if (paperDoc.isEmptyDoc && nextText !== "") {
          paperDoc.isEmptyDoc = false;
          paperDoc.leadingSep = "";
          pEl.classList.remove("is-empty");
          pEl.removeAttribute("data-placeholder");
        }
        _notifyPaperEdited(i, prev, i, offset);
        // Đoạn vừa sửa thì dấu của bản cũ không còn đúng
        if (!pn.querySelector(".pd") && !row.querySelector(".para-bar")) return;
        pn.textContent = String(paraNum);
        row.querySelectorAll(".para-bar, .para-old").forEach((el) => el.remove());
        _renderPaperMarks(_getActiveRefineMatches().length, _getFindingsByParagraph());
        if (sideCtx === "suavan") _renderSideContext();
      });

      pEl.addEventListener("keydown", (ev) => {
        if (paperReadOnly) return;
        if ((ev.ctrlKey || ev.metaKey) && (ev.key === "z" || ev.key === "Z") && !ev.shiftKey) {
          if (undoStack.length > 0) {
            ev.preventDefault();
            _restoreEdit(undoStack, redoStack);
          }
          return;
        }
        if ((ev.ctrlKey || ev.metaKey) && ((ev.key === "z" || ev.key === "Z") && ev.shiftKey || ev.key === "y" || ev.key === "Y")) {
          if (redoStack.length > 0) {
            ev.preventDefault();
            _restoreEdit(redoStack, undoStack);
          }
          return;
        }
        if (ev.key === "Enter" && !ev.shiftKey) {
          ev.preventDefault();
          const { start, end } = _getSelectedRangeInPara(pEl);
          const prev = _snapshot(i, start);
          const curTxt = paperDoc.paras[i] || "";
          const before = curTxt.slice(0, start);
          const after = curTxt.slice(end);
          paperDoc.isEmptyDoc = false;
          paperDoc.leadingSep = "";
          paperDoc.paras.splice(i, 1, before, after);
          paperDoc.seps.splice(i, 0, "\n\n");
          paraKeys.splice(i + 1, 0, {});
          _notifyPaperEdited(i, prev, i + 1, 0);
          _renderPaperParagraphs(i + 1, 0);
          return;
        }
        if (ev.key === "Backspace") {
          const { start, end } = _getSelectedRangeInPara(pEl);
          if (start === 0 && end === 0 && i > 0) {
            ev.preventDefault();
            const prev = _snapshot(i, start);
            const prevTxt = paperDoc.paras[i - 1] || "";
            const curTxt = paperDoc.paras[i] || "";
            const joinPos = prevTxt.length;
            paperDoc.paras[i - 1] = prevTxt + curTxt;
            paperDoc.paras.splice(i, 1);
            paperDoc.seps.splice(i - 1, 1);
            paraKeys.splice(i, 1);
            _notifyPaperEdited(i - 1, prev, i - 1, joinPos);
            _renderPaperParagraphs(i - 1, joinPos);
            return;
          }
        }
        if (ev.key === "Delete") {
          const { start, end } = _getSelectedRangeInPara(pEl);
          const curTxt = paperDoc.paras[i] || "";
          if (start === curTxt.length && end === curTxt.length && i < paperDoc.paras.length - 1) {
            ev.preventDefault();
            const prev = _snapshot(i, start);
            const nextTxt = paperDoc.paras[i + 1] || "";
            paperDoc.paras[i] = curTxt + nextTxt;
            paperDoc.paras.splice(i + 1, 1);
            paperDoc.seps.splice(i, 1);
            paraKeys.splice(i + 1, 1);
            _notifyPaperEdited(i, prev, i, curTxt.length);
            _renderPaperParagraphs(i, curTxt.length);
            return;
          }
        }
        if (ev.key === "ArrowUp" && i > 0) {
          const off = _getCaretOffsetInPara(pEl);
          if (off === 0) {
            ev.preventDefault();
            _setCaretInPara(i - 1, (paperDoc.paras[i - 1] || "").length);
          }
        }
        if (ev.key === "ArrowDown" && i < paperDoc.paras.length - 1) {
          const off = _getCaretOffsetInPara(pEl);
          if (off >= (paperDoc.paras[i] || "").length) {
            ev.preventDefault();
            _setCaretInPara(i + 1, 0);
          }
        }
      });

      pEl.addEventListener("paste", (ev) => {
        if (paperReadOnly) return;
        const clip = ev.clipboardData || window.clipboardData;
        if (!clip || typeof clip.getData !== "function") return;
        const plain = clip.getData("text/plain")?.normalize("NFC");
        if (typeof plain !== "string") return;
        ev.preventDefault();
        const { start, end } = _getSelectedRangeInPara(pEl);
        const prev = _snapshot(i, start);
        const curTxt = paperDoc.paras[i] || "";
        const merged = curTxt.slice(0, start) + plain + curTxt.slice(end);
        const parsed = _splitPaperDocument(merged);
        if (parsed.isEmptyDoc) {
          paperDoc.paras[i] = "";
          _notifyPaperEdited(i, prev);
          _renderPaperParagraphs(i, 0);
          return;
        }
        paperDoc.isEmptyDoc = false;
        paperDoc.leadingSep = "";
        paperDoc.paras.splice(i, 1, ...parsed.paras);
        const newSeps = parsed.seps.slice();
        paperDoc.seps.splice(i, 0, ...newSeps);
        const focusIdx = i + parsed.paras.length - 1;
        const focusOffset = Math.max(0, paperDoc.paras[focusIdx].length - (curTxt.length - end));
        paraKeys.splice(i + 1, 0, ...newSeps.map(() => ({})));
        _notifyPaperEdited(i, prev, focusIdx, focusOffset);
        _renderPaperParagraphs(focusIdx, focusOffset);
      });

      row.appendChild(pEl);

      if (isShowingOld) {
        const oldBox = document.createElement("div");
        oldBox.className = "para-old";
        const oLbl = document.createElement("small");
        oLbl.textContent = "Đoạn cũ, trước khi sửa văn";
        const oldText = document.createElement("p");
        if (rMatch.oldText) _inkAppendOldText(oldText, rMatch.oldText, rMatch.newText);
        else oldText.textContent = "(Đoạn mới thêm)";
        const acts = document.createElement("div");
        acts.className = "rel-act";
        const revertBtn = document.createElement("button");
        revertBtn.type = "button";
        revertBtn.className = "btn btn-sm";
        revertBtn.textContent = "Trả đoạn cũ";
        revertBtn.disabled = paperReadOnly;
        revertBtn.addEventListener("click", () => _revertPara(i, rMatch));
        const hideBtn = document.createElement("button");
        hideBtn.type = "button";
        hideBtn.className = "btn btn-sm btn-quiet";
        hideBtn.textContent = "Ẩn đoạn cũ";
        hideBtn.addEventListener("click", () => _toggleOldPara(i));
        acts.replaceChildren(revertBtn, hideBtn);
        oldBox.replaceChildren(oLbl, oldText, acts);
        row.appendChild(oldBox);
      }

      parasHost.appendChild(row);
    }

    seenFindings = new Set(openFindings.map(_signFinding));
    paperInk.refresh();
    paperInk.underline(_toInkMarks(refineMatches.filter((m) => shownOldKeys.has(paraKeys[m.paraIdx]) && m.oldText)));
    syncBlankSketch();

    if (findState.open) _updateFindHitsSummary();
    if (typeof focusParaIdx === "number") {
      _setCaretInPara(focusParaIdx, typeof caretOffset === "number" ? caretOffset : 0);
    }
  }

  // Tìm và thay (5.4)
  const _renderFindbar = () => {
    findbarHost.replaceChildren();
    findBtn.setAttribute("aria-pressed", findState.open ? "true" : "false");
    if (!findState.open) {
      _renderPaperParagraphs();
      return;
    }
    const bar = document.createElement("div");
    bar.className = "findbar";
    bar.setAttribute("role", "search");

    const qLbl = document.createElement("label");
    qLbl.htmlFor = "fq";
    qLbl.textContent = "Tìm";
    const qInput = document.createElement("input");
    qInput.type = "text";
    qInput.id = "fq";
    qInput.className = "input";
    qInput.autocomplete = "off";
    qInput.value = findState.query;

    const hitsSpan = document.createElement("span");
    hitsSpan.className = "hits";
    hitsSpan.id = "fhits";
    hitsSpan.setAttribute("role", "status");

    const prevBtn = document.createElement("button");
    prevBtn.type = "button";
    prevBtn.className = "btn btn-sm btn-icon";
    prevBtn.setAttribute("aria-label", "Chỗ trước");
    prevBtn.title = "Chỗ trước (Shift+Enter)";
    prevBtn.appendChild(_uiCreateIcon("i-up", "ic ic-sm"));

    const nextBtn = document.createElement("button");
    nextBtn.type = "button";
    nextBtn.className = "btn btn-sm btn-icon";
    nextBtn.setAttribute("aria-label", "Chỗ sau");
    nextBtn.title = "Chỗ sau (Enter)";
    nextBtn.appendChild(_uiCreateIcon("i-down", "ic ic-sm"));

    const rLbl = document.createElement("label");
    rLbl.htmlFor = "fr";
    rLbl.textContent = "Thay bằng";
    const rInput = document.createElement("input");
    rInput.type = "text";
    rInput.id = "fr";
    rInput.className = "input";
    rInput.autocomplete = "off";
    rInput.value = findState.replace;

    const repOneBtn = document.createElement("button");
    repOneBtn.type = "button";
    repOneBtn.className = "btn btn-sm";
    repOneBtn.textContent = "Thay";

    const repAllBtn = document.createElement("button");
    repAllBtn.type = "button";
    repAllBtn.className = "btn btn-sm";
    repAllBtn.textContent = "Thay hết";

    const sp = document.createElement("span");
    sp.className = "spacer";

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-sm btn-icon";
    closeBtn.setAttribute("aria-label", "Đóng tìm và thay");
    closeBtn.appendChild(_uiCreateIcon("i-x", "ic ic-sm"));

    qInput.addEventListener("input", () => {
      findState.query = qInput.value;
      findState.cur = 0;
      _renderPaperParagraphs();
      _updateFindHitsSummary(true);
    });
    qInput.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" || ev.isComposing) return;
      ev.preventDefault();
      (ev.shiftKey ? prevBtn : nextBtn).click();
    });
    rInput.addEventListener("input", () => {
      findState.replace = rInput.value;
    });
    prevBtn.addEventListener("click", () => {
      const n = parasHost.querySelectorAll("mark.hit").length;
      if (!n) return;
      findState.cur = (findState.cur + n - 1) % n;
      _updateFindHitsSummary(true);
    });
    nextBtn.addEventListener("click", () => {
      const n = parasHost.querySelectorAll("mark.hit").length;
      if (!n) return;
      findState.cur = (findState.cur + 1) % n;
      _updateFindHitsSummary(true);
    });
    const doReplace = (all) => {
      if (!findState.query || paperReadOnly) return;
      const previous = _snapshot(0, 0);
      let count = 0;
      if (all) {
        paperDoc.paras = paperDoc.paras.map((pt) => {
          const parts = pt.split(findState.query);
          count += parts.length - 1;
          return parts.join(findState.replace);
        });
      } else {
        let seen = 0;
        paperDoc.paras = paperDoc.paras.map((pt) => {
          const parts = pt.split(findState.query);
          if (parts.length === 1) return pt;
          let rebuilt = parts[0];
          for (let idx = 1; idx < parts.length; idx += 1) {
            if (seen === findState.cur && count === 0) {
              rebuilt += findState.replace;
              count += 1;
            } else {
              rebuilt += findState.query;
            }
            seen += 1;
            rebuilt += parts[idx];
          }
          return rebuilt;
        });
      }
      if (count === 0) return;
      _notifyPaperEdited(null, previous, 0);
      const replaced = paperDoc.paras
        .map((after, i) => ({ key: paraKeys[i], before: previous.doc.paras[i], after }))
        .filter((p) => p.after !== p.before);
      _renderPaperParagraphs();
      // Thay từng chỗ thì cho thấy ngay chỗ kế tiếp
      if (!all) _updateFindHitsSummary(true);
      const repMsg =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("w_replaced", { k: count })
          : { title: `Đã thay ${count} chỗ.`, button: "Hoàn tác" };
      showToast(repMsg.title, {
        undoLabel: repMsg.button || "Hoàn tác",
        onUndo: () => {
          if (isStaleLoad() || paperReadOnly) return;
          // Chỉ trả những đoạn còn y như lúc vừa thay; đoạn đã sửa thêm thì giữ nguyên
          const beforeUndo = _snapshot(0, 0);
          let kept = 0;
          let isChanged = false;
          for (const p of replaced) {
            const i = paraKeys.indexOf(p.key);
            if (i < 0 || paperDoc.paras[i] === p.before) continue;
            if (paperDoc.paras[i] === p.after) {
              paperDoc.paras[i] = p.before;
              isChanged = true;
            } else kept += 1;
          }
          if (isChanged) {
            _notifyPaperEdited(null, beforeUndo, 0);
            _renderPaperParagraphs();
          }
          if (kept) showToast(_uiGetMessage(isChanged ? "w_replace_kept" : "w_replace_not_undone", { k: kept }).title);
        },
      });
    };
    repOneBtn.addEventListener("click", () => doReplace(false));
    repAllBtn.addEventListener("click", () => doReplace(true));
    closeBtn.addEventListener("click", () => {
      findState.open = false;
      _renderFindbar();
      findBtn.focus();
    });

    bar.appendChild(qLbl);
    bar.appendChild(qInput);
    bar.appendChild(hitsSpan);
    bar.appendChild(prevBtn);
    bar.appendChild(nextBtn);
    bar.appendChild(rLbl);
    bar.appendChild(rInput);
    bar.appendChild(repOneBtn);
    bar.appendChild(repAllBtn);
    bar.appendChild(sp);
    bar.appendChild(closeBtn);
    findbarHost.appendChild(bar);
    _renderPaperParagraphs();
    qInput.focus();
    if (qInput.value) qInput.select();
  };

  findBtn.addEventListener("click", () => {
    findState.open = !findState.open;
    _renderFindbar();
  });

  // Thanh nổi bôi chữ (5.5)
  const floatbar = document.getElementById("ui-floatbar");
  const _hideFloatbar = () => {
    if (floatbar) floatbar.hidden = true;
  };
  const _setupFloatbarButtons = () => {
    if (!floatbar) return;
    floatbar.replaceChildren();
    const avoidBtn = document.createElement("button");
    avoidBtn.type = "button";
    avoidBtn.className = "btn btn-sm";
    avoidBtn.appendChild(_uiCreateIcon("i-ban", "ic ic-sm"));
    avoidBtn.appendChild(document.createTextNode("Thêm vào danh sách tránh"));
    avoidBtn.addEventListener("click", () => {
      _hideFloatbar();
      _switchSideContext("chon");
      setTimeout(() => {
        const altInput = sideCtxSec.querySelector("#av-alt");
        if (altInput && typeof altInput.focus === "function") altInput.focus();
      }, 40);
    });

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn btn-sm";
    copyBtn.appendChild(_uiCreateIcon("i-copy", "ic ic-sm"));
    copyBtn.appendChild(document.createTextNode("Chép"));
    copyBtn.addEventListener("click", () => {
      if (selectedText && typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(selectedText).catch(() => {});
      }
      _hideFloatbar();
      showToast(
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("w_copied").title
          : "Đã chép đoạn đang chọn."
      );
    });

    floatbar.appendChild(avoidBtn);
    floatbar.appendChild(copyBtn);
  };
  _setupFloatbarButtons();
  // Bấm vào thanh nổi thì chữ đang bôi vẫn còn bôi
  if (floatbar) floatbar.onpointerdown = (ev) => ev.preventDefault();
  _activeEditorScrollHandler = _hideFloatbar;
  window.addEventListener("scroll", _activeEditorScrollHandler, { passive: true });

  _activeEditorSelectionHandler = () => {
    if (!floatbar || isStaleLoad() || !paperArticle.isConnected) {
      _hideFloatbar();
      return;
    }
    if (typeof window.getSelection !== "function") return;
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.anchorNode || !paperArticle.contains(sel.anchorNode)) {
      _hideFloatbar();
      return;
    }
    const txt = sel.toString().trim();
    if (!txt) {
      _hideFloatbar();
      return;
    }
    selectedText = txt;
    let node = sel.anchorNode;
    if (node && node.nodeType === 3) node = node.parentNode;
    const pEl = node && typeof node.closest === "function" ? node.closest("p.para-p") : null;
    if (pEl) {
      selectedParaNum = Number(pEl.getAttribute("data-n") || 1);
    }
    try {
      const rect = sel.getRangeAt(0).getBoundingClientRect();
      if (typeof _uiPlaceFloatbar === "function") {
        _uiPlaceFloatbar(floatbar, rect, stickyTop.getBoundingClientRect().bottom);
      } else {
        floatbar.hidden = false;
      }
    } catch (_e) {
      _hideFloatbar();
    }
  };
  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("selectionchange", _activeEditorSelectionHandler);
  }

  // Danh sách tránh của sách, dùng ở mục gập "Danh sách tránh" và ở "Đoạn đang chọn"
  const _buildAvoidList = () => {
    const ul = document.createElement("ul");
    ul.className = "pairs";
    avoidPairs.forEach((pair) => {
      const li = document.createElement("li");
      const txtSpan = document.createElement("span");
      txtSpan.textContent = pair.avoid_text || "";
      if (pair.prefer_text) {
        const alt = document.createElement("small");
        alt.textContent = `dùng thay: ${pair.prefer_text}`;
        txtSpan.appendChild(alt);
      }
      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.className = "link";
      rmBtn.textContent = "Gỡ";
      rmBtn.setAttribute("aria-label", `Gỡ "${pair.avoid_text || ""}"`);
      rmBtn.addEventListener("click", () => _removeAvoidPair(pair));
      li.replaceChildren(txtSpan, rmBtn);
      ul.appendChild(li);
    });
    return ul;
  };
  const _refreshAvoidLists = () => {
    avoidCollapsible.summaryEl.textContent = _uiGetMessage("w_avoid_count", { k: avoidPairs.length }).title;
    const hint = document.createElement("p");
    hint.className = "small";
    hint.textContent = _uiGetMessage("w_avoid_empty").title;
    avoidBody.replaceChildren(_buildAvoidList(), hint);
    _renderSideContext();
  };
  const _removeAvoidPair = async (pair) => {
    try {
      await callApi(`/api/style_avoid_pairs/${pair.id}`, { method: "DELETE" });
    } catch (_e) {
      return; // Lỗi đã hiện qua callApi
    }
    avoidPairs = avoidPairs.filter((x) => Number(x.id) !== Number(pair.id));
    _refreshAvoidLists();
    const rMsg = _uiGetMessage("w_avoid_removed");
    showToast(rMsg.title, {
      undoLabel: rMsg.button,
      onUndo: async () => {
        const reAdded = await callApi(`/api/books/${chapter.book_id}/style_avoid_pairs`, {
          method: "POST",
          body: {
            avoid_text: pair.avoid_text || "",
            prefer_text: pair.prefer_text || "",
            note: pair.note || "",
          },
        });
        avoidPairs.push(reAdded);
        _refreshAvoidLists();
      },
    });
  };

  // Cột bên mỗi lúc nói một chuyện: lượt viết, chương này, chỗ máy thấy, vừa sửa văn, đoạn đang chọn
  const _SIDE_TITLES = { chon: "Đoạn đang chọn", kiem: "Chỗ máy kiểm thấy", suavan: "Vừa sửa văn" };
  function _showSideContext(nextCtx) {
    sideCtx = nextCtx;
    if (sideCtx !== "kiem") activeIssueId = null;
    const isTab = !_SIDE_TITLES[sideCtx];
    const show = (el, visible) => {
      el.hidden = !visible;
      el.classList.toggle("hidden", !visible);
    };
    show(sideTabs, isTab);
    show(sideTitle, !isTab);
    show(runSec, sideCtx === "luot");
    show(chapterMetaSec, sideCtx === "chuong");
    show(sideCtxSec, !isTab);
    sideTitle.textContent = _SIDE_TITLES[sideCtx] || "";
    sideTabButtons.forEach((btn) =>
      btn.setAttribute("aria-pressed", btn.dataset.ctx === sideCtx ? "true" : "false")
    );
    aiPanel.scrollTop = 0;
    _renderSideContext();
    _renderPaperParagraphs();
  }
  function _switchSideContext(nextCtx) {
    // Viết tập trung giấu cột bên: mở cột bên thì thoát ra, đoạn đang xem đứng yên trên màn hình
    const topOf = (i) => parasHost.children[i].getBoundingClientRect().top;
    const line = stickyTop.getBoundingClientRect().bottom;
    const i = isFocusMode()
      ? Array.from(parasHost.children).findIndex((el) => el.getBoundingClientRect().bottom > line)
      : -1;
    const before = i < 0 ? 0 : topOf(i);
    if (isFocusMode()) focusBtn.click();
    _showSideContext(nextCtx);
    setSideOpen(true);
    if (i < 0) return;
    window.LandscapeStrip?.sync();
    window.scrollBy({ top: topOf(i) - before, behavior: "instant" });
  }

  function _renderSideContext() {
    sideCtxSec.replaceChildren();
    if (!_SIDE_TITLES[sideCtx]) return;

    const backBtn = document.createElement("button");
    backBtn.type = "button";
    backBtn.className = "link side-back";
    backBtn.textContent = "Về chương này";
    backBtn.addEventListener("click", () => {
      _switchSideContext("chuong");
      sideTabButtons[1].focus();
    });
    sideCtxSec.appendChild(backBtn);

    if (sideCtx === "chon") {
      const selBox = document.createElement("div");
      selBox.className = "ctx-sel";
      selBox.textContent = selectedText || "(chưa chọn)";
      sideCtxSec.appendChild(selBox);

      const metaDiv = document.createElement("div");
      metaDiv.className = "muted ctx-meta";
      metaDiv.textContent = selectedText
        ? `${selectedText.length} ký tự, ở đoạn ${selectedParaNum}`
        : typeof _uiGetMessage === "function"
          ? _uiGetMessage("w_avoid_empty").title
          : "Hãy bôi một đoạn trong chương để thêm.";
      sideCtxSec.appendChild(metaDiv);

      const field = document.createElement("div");
      field.className = "field";
      const fLbl = document.createElement("label");
      fLbl.className = "f-label";
      fLbl.htmlFor = "av-alt";
      fLbl.appendChild(document.createTextNode("Thêm vào danh sách tránh "));
      if (typeof _uiCreateInfoButton === "function") {
        fLbl.appendChild(_uiCreateInfoButton("ed_avoid", "Danh sách tránh"));
      }
      const altInput = document.createElement("input");
      altInput.type = "text";
      altInput.id = "av-alt";
      altInput.className = "input";
      altInput.placeholder = "Dùng thay (không bắt buộc)";
      altInput.value = avoidDraftAlt;
      altInput.addEventListener("input", () => {
        avoidDraftAlt = altInput.value;
      });
      const foot = document.createElement("div");
      foot.className = "fb-foot";
      const cnt = document.createElement("span");
      cnt.className = "muted ctx-count";
      cnt.textContent =
        typeof _uiGetMessage === "function"
          ? _uiGetMessage("w_avoid_count", { k: avoidPairs.length }).title
          : `Sách đang tránh ${avoidPairs.length} trong 12 cặp.`;
      const fSp = document.createElement("span");
      fSp.className = "spacer";
      const saveAvoidBtn = document.createElement("button");
      saveAvoidBtn.type = "button";
      saveAvoidBtn.className = "btn btn-sm btn-primary";
      saveAvoidBtn.textContent = "Lưu vào sách";
      const fullWhy = document.createElement("span");
      fullWhy.className = "locked-why";
      if (avoidPairs.length >= 12) {
        const whyTxt =
          typeof _uiGetMessage === "function"
            ? _uiGetMessage("w_avoid_full").title
            : "Sách đã đủ 12 cặp tránh.";
        if (typeof _uiBindLockedButton === "function") {
          _uiBindLockedButton(saveAvoidBtn, fullWhy, whyTxt);
        } else {
          saveAvoidBtn.setAttribute("aria-disabled", "true");
          fullWhy.textContent = whyTxt;
        }
      }
      saveAvoidBtn.addEventListener("click", async () => {
        if (avoidPairs.length >= 12) return;
        if (!selectedText) {
          showToast(
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("w_avoid_empty").title
              : "Hãy bôi một đoạn trong chương để thêm.",
            true
          );
          return;
        }
        try {
          const created = await callApi(`/api/books/${chapter.book_id}/style_avoid_pairs`, {
            method: "POST",
            body: {
              avoid_text: selectedText,
              prefer_text: altInput.value.trim(),
              note: `Chương ${chapter.number}`,
            },
          });
          avoidPairs.push(created);
          avoidDraftAlt = "";
          _refreshAvoidLists();
          const aMsg =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("w_avoid_added")
              : { title: "Đã thêm vào danh sách tránh của sách.", button: "Hoàn tác" };
          showToast(aMsg.title, {
            undoLabel: aMsg.button || "Hoàn tác",
            onUndo: async () => {
              await callApi(`/api/style_avoid_pairs/${created.id}`, { method: "DELETE" });
              avoidPairs = avoidPairs.filter((x) => Number(x.id) !== Number(created.id));
              _refreshAvoidLists();
            },
          });
        } catch (_e) {
          // Lỗi đã hiện qua callApi
        }
      });
      foot.appendChild(cnt);
      foot.appendChild(fSp);
      foot.appendChild(saveAvoidBtn);
      field.appendChild(fLbl);
      field.appendChild(altInput);
      field.appendChild(foot);
      if (avoidPairs.length >= 12) field.appendChild(fullWhy);
      sideCtxSec.appendChild(field);

      const listSec = document.createElement("div");
      listSec.className = "side-sec";
      const listLbl = document.createElement("div");
      listLbl.className = "label-sm";
      listLbl.textContent = "Sách này đang tránh";
      listSec.replaceChildren(listLbl, _buildAvoidList());
      sideCtxSec.appendChild(listSec);
      return;
    }

    if (sideCtx === "kiem") {
      const fMap = _getFindingsByParagraph();
      const entries = [];
      fMap.forEach((arr, idx) => {
        for (const f of arr) entries.push({ paraIdx: idx, paraNum: idx === null ? null : idx + 1, f });
      });
      const currentEntry =
        entries.find((e) => Number(e.f.id) === Number(activeIssueId)) || entries[0] || null;
      if (!currentEntry) {
        const emptyP = document.createElement("p");
        emptyP.className = "muted";
        emptyP.textContent = "Không còn chỗ nào máy kiểm thấy ở chương này.";
        sideCtxSec.appendChild(emptyP);
        return;
      }
      activeIssueId = currentEntry.f.id;
      const iss = currentEntry.f;
      const sev = iss.severity === "block" || iss.severity === "observe" ? iss.severity : "suggest";
      const card = document.createElement("div");
      card.className = "issue-card";
      const lvl = document.createElement("span");
      lvl.className = `lvl ${sev}`;
      lvl.textContent = _severityLabel(sev);
      card.appendChild(lvl);

      const titleP = document.createElement("p");
      const phrase = iss.rule_id === "NHIP_005_NGRAM" ? _ktMatchedText(iss, currentContent) : "";
      const titleText = _ktFindingLabel(iss, phrase);
      titleP.textContent = titleText;
      if (currentEntry.paraNum !== null) {
        titleP.textContent = typeof _uiGetMessage === "function"
          ? _uiGetMessage("w_issue_at", { issue: titleText, p: currentEntry.paraNum }).title
          : `${titleText} ở đoạn ${currentEntry.paraNum}.`;
      }
      card.appendChild(titleP);

      if (iss.advice) {
        const advP = document.createElement("p");
        advP.className = "muted";
        advP.textContent = phrase
          ? _uiGetMessage("kt_repeat_advice").title
          : _cleanFindingText(iss.advice);
        card.appendChild(advP);
      }

      const acts = document.createElement("div");
      acts.className = "rel-act";
      const goBtn = document.createElement("button");
      goBtn.type = "button";
      goBtn.className = "btn btn-sm";
      goBtn.textContent = `Đến đoạn ${currentEntry.paraNum}`;
      goBtn.addEventListener("click", () => {
        if (isNarrowScreen()) setSideOpen(false);
        _scrollToPara(currentEntry.paraNum);
        _setCaretInPara(currentEntry.paraIdx, 0);
      });
      const skipBtn = document.createElement("button");
      skipBtn.type = "button";
      skipBtn.className = "btn btn-sm";
      skipBtn.textContent = "Bỏ qua chỗ này";
      skipBtn.addEventListener("click", async () => {
        skipBtn.disabled = true;
        try {
          await callApi(`/api/findings/${iss.id}`, {
            method: "PUT",
            body: { status: "dismissed" },
          });
          openFindings = openFindings.filter((x) => Number(x.id) !== Number(iss.id));
          reloadChapterInfo();
          showToast(
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("w_issue_skipped").title
              : "Đã bỏ qua chỗ này."
          );
          activeIssueId = null;
          _renderPaperParagraphs();
          _renderSideContext();
        } catch (_e) {
          skipBtn.disabled = false;
        }
      });
      if (currentEntry.paraNum !== null) acts.appendChild(goBtn);
      acts.appendChild(skipBtn);
      card.appendChild(acts);
      sideCtxSec.appendChild(card);

      const others = entries.filter((e) => Number(e.f.id) !== Number(iss.id));
      const otherSec = document.createElement("div");
      otherSec.className = "side-sec";
      const oLbl = document.createElement("div");
      oLbl.className = "label-sm";
      oLbl.textContent = "Chỗ khác trong chương";
      otherSec.appendChild(oLbl);
      if (others.length > 0) {
        const srows = document.createElement("div");
        srows.className = "srows";
        for (const o of others) {
          const sr = document.createElement("div");
          sr.className = "srow";
          const b = document.createElement("button");
          b.type = "button";
          b.className = "srow-h";
          const oSev = o.f.severity === "block" || o.f.severity === "observe" ? o.f.severity : "suggest";
          const dot = document.createElement("i");
          dot.className = `mark-ring ${oSev}`;
          dot.textContent = o.paraNum === null ? "" : String(o.paraNum);
          dot.title = _severityLabel(oSev);
          const t = document.createElement("span");
          t.className = "srow-t";
          const label = _resolveFindingGroup(o.f).label;
          t.textContent = label;
          b.appendChild(dot);
          b.appendChild(t);
          b.addEventListener("click", () => {
            activeIssueId = o.f.id;
            _renderPaperParagraphs();
            _renderSideContext();
            if (o.paraNum !== null) _scrollToPara(o.paraNum);
            sideCtxSec.querySelector(".issue-card .btn")?.focus({ preventScroll: true });
          });
          sr.appendChild(b);
          srows.appendChild(sr);
        }
        otherSec.appendChild(srows);
      }
      const openCheckBtn = document.createElement("button");
      openCheckBtn.type = "button";
      openCheckBtn.className = "btn btn-quiet btn-sm";
      openCheckBtn.textContent = "Mở trang Kiểm tra";
      openCheckBtn.addEventListener("click", () => navigateTo(`#/chapters/${chapterId}/findings`));
      otherSec.appendChild(openCheckBtn);
      sideCtxSec.appendChild(otherSec);
      return;
    }

    if (sideCtx === "suavan") {
      const rem = _getActiveRefineMatches();
      const sumP = document.createElement("p");
      sumP.className = "ctx-sum";
      sumP.textContent =
        rem.length > 0
          ? typeof _uiGetMessage === "function"
            ? _uiGetMessage("w_refined_summary", { k: rem.length }).title
            : `Bước Sửa văn vừa đổi ${rem.length} đoạn trong chương.`
          : typeof _uiGetMessage === "function"
            ? _uiGetMessage("w_refined_all_back").title
            : "Đã trả lại mọi đoạn.";
      sideCtxSec.appendChild(sumP);

      const srows = document.createElement("div");
      srows.className = "srows";
      for (const m of rem) {
        const sr = document.createElement("div");
        sr.className = "srow";
        const b = document.createElement("button");
        b.type = "button";
        b.className = "srow-h";
        const num = document.createElement("i");
        num.className = "mark-bar";
        num.textContent = String(m.paraNum);
        const t = document.createElement("span");
        t.className = "srow-t is-cut";
        t.textContent = m.newText;
        b.setAttribute("aria-label", `Đoạn ${m.paraNum}: ${m.newText.slice(0, 48)}`);
        b.replaceChildren(num, t);
        // Mở luôn đoạn cũ để so hai bản
        b.addEventListener("click", () => {
          if (isNarrowScreen()) setSideOpen(false);
          shownOldKeys.add(paraKeys[m.paraIdx]);
          _renderPaperParagraphs();
          _scrollToPara(m.paraNum);
          parasHost.querySelector(`#para-${m.paraNum} .para-bar`)?.focus({ preventScroll: true });
        });
        sr.appendChild(b);
        srows.appendChild(sr);
      }
      sideCtxSec.appendChild(srows);
    }
  }

  // Lý do chưa nhờ AI sửa văn được; rỗng là được. Cùng các điều kiện máy chủ kiểm
  const getRefineLock = () => {
    const n = chapter.number;
    if (chapter.middle_locked) return _uiGetMessage("kt_refine_locked", { n }).title;
    if (!textarea.value.trim()) return _uiGetMessage("kt_refine_empty", { n }).title;
    if (isRefining) return _uiGetMessage("kt_refining", { n }).title;
    if (activeChapterRun && !["done", "error"].includes(activeChapterRun.status)) {
      return _uiGetMessage("kt_refine_busy", { n }).title;
    }
    // AI sửa trên bản mới nhất ở máy chủ, nên trang phải đang hiện đúng bản ấy
    return newVersionState ? describeNewVersion().nMsg.title : "";
  };
  const saveTextFully = async () => {
    while (isSaving) await new Promise((resolve) => setTimeout(resolve, 100));
    return textarea.value === currentContent || performSave({ quietSuccessToast: true });
  };
  const openRefineDialog = (trigger) =>
    _openRefineConfirmDialog({
      chapterNumber: chapter.number,
      isManual: currentVersionSource === "manual",
      trigger,
      hasUnsavedText: () => textarea.value !== currentContent,
      saveText: saveTextFully,
      onConfirm: runRefine,
    });
  const runRefine = async () => {
    const n = chapter.number;
    // Chữ gõ thêm lúc AI đang sửa sẽ không có trong bản sửa, nên giấy tạm chỉ để đọc
    isRefining = true;
    textarea.readOnly = true;
    _renderPaperParagraphs();
    let result = null;
    let error = null;
    try {
      result = await callApi(`/api/chapters/${chapterId}/refine`, { method: "POST", silentError: true });
    } catch (e) {
      error = e;
    }
    if (!isStaleLoad()) {
      isRefining = false;
      textarea.readOnly = false;
      if (!error) await reloadChapterInfo();
      if (newVersionState && !isDirty) await openNewVersion();
      else await reloadPaperMarks();
      if (result?.refined && !isStaleLoad()) paperInk.playRewrite(_toInkMarks(_getActiveRefineMatches()));
    }
    if (error) {
      const m = error.code ? _uiGetMessage(error.code, { n }) : null;
      if (m && m.title) showToast([m.title, m.body].filter(Boolean).join(" "), true);
      else _reportFindingsError(error);
      return;
    }
    const isChecked = !(result.warnings || []).some((w) => w && w.code === "kt_refine_saved_check_failed");
    if (!isChecked) {
      showToast(_uiGetMessage("kt_refine_saved_check_failed", { n }).title, true);
      return;
    }
    if (!isStaleLoad() && openFindings.some((f) => _isRefineUnresolvedFinding(f))) {
      showToast(_uiGetMessage("kt_refine_failed", { n }).title, true);
      return;
    }
    const okMsg = _uiGetMessage("kt_refined", { n });
    showToast(okMsg.title, {
      undoLabel: okMsg.button,
      onUndo: () => navigateTo(`#/chapters/${chapterId}/findings/compare`),
    });
  };

  // Menu Nhờ AI: mọi việc gọi AI với chương này, và chỗ xem AI nhận gì, trả gì
  const getAskAiItems = () => {
    const hasText = currentContent.trim().length > 0;
    const canRewrite = Boolean(curOverviewChap ? curOverviewChap.rewrite_allowed : !chapter.middle_locked && currentContent.trim().length > 0);
    const rewriteWhy = canRewrite
      ? null
      : !hasText && !chapter.middle_locked
        ? _uiGetMessage("ed_ai_rewrite_empty").title
        : _uiGetMessage((curOverviewChap && curOverviewChap.rewrite_lock_code) || "run_middle_locked", {
            n: chapter.number,
          }).title;
    const askRewrite = _uiGetMessage("ask_ai_rewrite");
    const askPack = _uiGetMessage("ask_ai_pack");
    const askCalls = _uiGetMessage("ask_ai_calls");
    const resave = _uiGetMessage("ed_ai_resave");
    const refiningWhy = isRefining ? _uiGetMessage("kt_refining", { n: chapter.number }).title : null;
    return [
      {
        label: "Sửa văn lại",
        hint: "AI viết lại cả chương cho bớt lỗi văn, giữ nguyên nội dung.",
        icon: "i-pen",
        disabledReason: getRefineLock(),
        onClick: () => openRefineDialog(askAiBtn),
      },
      {
        label: askRewrite.title,
        hint: askRewrite.body,
        icon: "i-refresh",
        disabledReason: refiningWhy || rewriteWhy,
        onClick: async () => {
          let preview = null;
          try {
            preview = await callApi(`/api/chapters/${chapterId}/reset_preview`);
          } catch (_e) {
            return;
          }
          const nextWaiting =
            typeof _findNextChapterWaitingOutline === "function"
              ? await _findNextChapterWaitingOutline(chapter.book_id, chapter.number, bookOverview)
              : null;
          const rwMsg =
            typeof _uiGetMessage === "function"
              ? _uiGetMessage("run_rewrite_confirm", { n: chapter.number })
              : { title: `Cho AI viết lại chương ${chapter.number}?`, body: "", button: "Viết lại chương" };
          const body = document.createElement("div");
          body.className = "dlg-stack";
          if (rwMsg.body) {
            const pEl = document.createElement("p");
            pEl.textContent = rwMsg.body;
            body.appendChild(pEl);
          }
          if (nextWaiting && typeof _appendRewriteNextOutlineNotice === "function") {
            _appendRewriteNextOutlineNotice(body, chapter.number, nextWaiting);
          }
          if (typeof _appendResetPreviewBlocks === "function") {
            _appendResetPreviewBlocks(body, preview);
          }
          const dirWrap =
            typeof _buildDirectionFieldBlock === "function"
              ? _buildDirectionFieldBlock(
                  "ed-rewrite-dir",
                  "ed-rewrite-err",
                  "Ví dụ: Viết lại cảnh mở đầu cho nhịp chậm hơn."
                )
              : null;
          if (dirWrap) body.appendChild(dirWrap.wrap);
          if (typeof _uiOpenDialog === "function") {
            _uiOpenDialog({
              title: rwMsg.title,
              bodyNode: body,
              wide: true,
              trigger: askAiBtn,
              initialFocus: dirWrap ? dirWrap.ta : undefined,
              actions: [
                { label: "Thôi", onClick: () => _uiCloseDialog(true, true) },
                {
                  label: rwMsg.button || `Viết lại chương ${chapter.number}`,
                  icon: "i-refresh",
                  primary: true,
                  onClick: async () => {
                    const dir =
                      dirWrap && typeof _validateRunDirection === "function"
                        ? _validateRunDirection(dirWrap.ta, dirWrap.errEl)
                        : dirWrap
                          ? dirWrap.ta.value.trim()
                          : "";
                    if (!dir) return;
                    try {
                      const createdRun = await _createRewriteRun(chapterId, dir);
                      if (!createdRun) return;
                      _uiCloseDialog(false, false);
                      if (typeof _syncWritingRunImmediate === "function" && createdRun && createdRun.id) {
                        _syncWritingRunImmediate(createdRun);
                      }
                      renderEditorScreen(container, chapterId);
                    } catch (_e) {
                      // Lỗi đã hiện qua callApi
                    }
                  },
                },
              ],
            });
          }
        },
      },
      {
        label: resave.title,
        icon: "i-time",
        hint: hasText && needsResave ? _uiGetMessage("ed_ai_resave_due").title : resave.body,
        disabledReason: refiningWhy
          ? refiningWhy
          : chapter.middle_locked
          ? _uiGetMessage("w_chron_locked").title
          : !hasText
            ? _uiGetMessage("ch_chron_empty", { n: chapter.number }).title
            : isSummarizing
              ? _uiGetMessage("w_chron_running").title
              : null,
        onClick: () => chronSaveBtn.click(),
      },
      {
        label: askPack.title,
        hint: askPack.body,
        icon: "i-eye",
        onClick: () => openContextPackDrawer(cpRoleSelect.value || "draft", askAiBtn),
      },
      {
        label: askCalls.title,
        hint: askCalls.body,
        icon: "i-pulse",
        onClick: () => navigateTo(`#/books/${chapter.book_id}/writing_steps`),
      },
    ];
  };

  // Menu ⋯: việc phụ, không gọi AI
  moreMenuBtn.addEventListener("click", () => {
    const savedOnly = isDirty ? "Xuất bản đã lưu" : null;
    _uiOpenMenu(moreMenuBtn, [
      {
        label: "Phiên bản của chương",
        icon: "i-history",
        onClick: () => {
          historyOpen = true;
          refreshHistoryDrawer(true, moreMenuBtn);
        },
      },
      {
        label: "Tải chương (TXT)",
        hint: savedOnly,
        icon: "i-download",
        onClick: () => {
          window.location.href = `/api/chapters/${chapterId}/export?export_format=txt`;
        },
      },
      {
        label: "Tải chương (Markdown)",
        hint: savedOnly,
        icon: "i-download",
        onClick: () => {
          window.location.href = `/api/chapters/${chapterId}/export?export_format=md`;
        },
      },
    ]);
  });

  // Lần đầu dựng tờ giấy đoạn và cột bên
  _refreshAvoidLists();
  _showSideContext("chuong");
  const overviewRun = curOverviewChap && curOverviewChap.writing_run;
  openSideForRun(overviewRun?.status === "error" && chapter.middle_locked ? null : overviewRun);

  if (opts && opts.findingId != null && Array.isArray(openFindings) && openFindings.length > 0) {
    const targetFinding = openFindings.find(
      (f) => f && Number(f.id) === Number(opts.findingId) && String(f.status || "open") === "open"
    );
    if (targetFinding) {
      activeIssueId = targetFinding.id;
      _switchSideContext("kiem");
      const fMap = _getFindingsByParagraph();
      let targetParaIdx = null;
      fMap.forEach((arr, idx) => {
        if (targetParaIdx !== null) return;
        if (arr.some((f) => Number(f.id) === Number(targetFinding.id))) {
          targetParaIdx = idx;
        }
      });
      if (targetParaIdx !== null && typeof parasHost !== "undefined" && parasHost) {
        const paraNode = parasHost.querySelector(
          `[data-para-index="${targetParaIdx}"]`
        );
        if (paraNode && typeof paraNode.scrollIntoView === "function") {
          paraNode.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }
    }
  }

  _activeEditorKeyHandler = (ev) => {
    if (!shell.hidden && (ev.ctrlKey || ev.metaKey) && (ev.key === "f" || ev.key === "F")) {
      ev.preventDefault();
      findState.open = true;
      _renderFindbar();
      return;
    }
    if ((ev.ctrlKey || ev.metaKey) && (ev.key === "s" || ev.key === "S")) {
      ev.preventDefault();
      saveAll();
      return;
    }
    if (ev.key === "Escape") {
      if (ev.defaultPrevented) return;
      const topDialog = document.getElementById("ui-dialog");
      const topDrawer = document.getElementById("ui-drawer");
      const topPop = document.getElementById("ui-pop");
      const topMenu = document.getElementById("ui-menu");
      const topModal = document.getElementById("modal-root");
      if (
        (topDialog && !topDialog.hidden) ||
        (topDrawer && !topDrawer.hidden) ||
        (topPop && !topPop.hidden) ||
        (topMenu && !topMenu.hidden) ||
        (topModal && !topModal.classList.contains("hidden"))
      ) {
        return;
      }
      if (historyOpen) {
        ev.preventDefault();
        closeHistoryDrawer(true);
        return;
      }
      if (contextPackOpen) {
        ev.preventDefault();
        closeContextPackDrawer(true);
        return;
      }
      if (findState.open) {
        ev.preventDefault();
        findState.open = false;
        _renderFindbar();
        findBtn.focus();
        return;
      }
      if (sideOpen) {
        ev.preventDefault();
        closeSide();
        return;
      }
      if (grid.classList.contains("has-toc") && !isNarrowScreen()) {
        ev.preventDefault();
        setTocOpen(false);
        tocBtn.focus();
      }
    }
  };
  window.addEventListener("keydown", _activeEditorKeyHandler);

  const placeFromReader = _takeChapterPlace(chapterId);
  if (livePlace && !shell.hidden && (!autoSideKey || autoSideKey === livePlace.autoSideKey)) {
    if (livePlace.side === "luot" || livePlace.side === "chuong") _switchSideContext(livePlace.side);
    else setSideOpen(false);
  }
  // Chữ và bề rộng còn nguyên thì về đúng từng điểm ảnh; đã đổi thì về đoạn đang xem
  const isSamePage = livePlace && livePlace.versionId === currentVersionId && livePlace.width === window.innerWidth;
  const placeAt = livePlace ? livePlace.at : placeFromReader;
  if (shell.hidden) return;
  if (wantsPack) openContextPackDrawer("draft", askAiBtn);
  if (livePlace && (isSamePage || placeAt === null)) {
    window.LandscapeStrip?.sync();
    window.scrollTo({ top: livePlace.y, behavior: "instant" });
  } else if (placeAt !== null) {
    _scrollToPlace(placeAt, _getPaperRows(), stickyTop);
  }
}

/* ==========================================================================
   Mực trên tờ giấy viết: chữ chưa lưu còn ướt, lưu xong thì khô;
   AI sửa văn xong thì chữ mới thấm lên. Chỉ tô màu bằng CSS.highlights,
   không chèn gì vào ô chữ đang gõ, nên không đụng tới con trỏ, bộ gõ hay chữ sẽ lưu.
   ========================================================================== */

const _INK_WAIT_MS = 250; // ngừng gõ chừng này mới tô, lúc đang gõ thì để yên
const _INK_DRY_MS = 1100;
const _INK_REWRITE_MS = 1900;

/** Chỗ khác nhau giữa hai bản của một đoạn, tính theo tiếng: {cut, added}, mỗi phần là [[đầu, cuối], …]. */
function _inkCompareWords(oldText, newText) {
  const a = String(oldText || "").match(/\s+|\S+/g) || [];
  const b = String(newText || "").match(/\s+|\S+/g) || [];
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head += 1;
  let tail = 0;
  while (tail < a.length - head && tail < b.length - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail += 1;
  const m = a.length - head - tail;
  const n = b.length - head - tail;
  const keptA = new Uint8Array(m);
  const keptB = new Uint8Array(n);
  // Đoạn quá dài thì coi cả khúc giữa là mới, để không khựng
  if (m && n && m * n <= 400000) {
    const stride = n + 1;
    const best = new Uint16Array((m + 1) * stride);
    for (let i = m - 1; i >= 0; i -= 1) {
      for (let j = n - 1; j >= 0; j -= 1) {
        best[i * stride + j] =
          a[head + i] === b[head + j]
            ? best[(i + 1) * stride + j + 1] + 1
            : Math.max(best[(i + 1) * stride + j], best[i * stride + j + 1]);
      }
    }
    for (let i = 0, j = 0; i < m && j < n; ) {
      if (a[head + i] === b[head + j]) {
        keptA[i] = 1;
        keptB[j] = 1;
        i += 1;
        j += 1;
      } else if (best[(i + 1) * stride + j] >= best[i * stride + j + 1]) i += 1;
      else j += 1;
    }
  }
  const collect = (tokens, kept) => {
    const spans = [];
    let at = 0;
    tokens.forEach((token, k) => {
      const inMiddle = k >= head && k < tokens.length - tail;
      if (inMiddle && !kept[k - head]) {
        const last = spans.at(-1);
        if (last && last[1] === at) last[1] += token.length;
        else spans.push([at, at + token.length]);
      }
      at += token.length;
    });
    return spans;
  };
  return { cut: collect(a, keptA), added: collect(b, keptB) };
}

/** Ghi bản cũ của một đoạn vào parent, chữ đã bị bỏ hay thay thì nằm trong <del>. */
function _inkAppendOldText(parent, oldText, newText) {
  let at = 0;
  for (const [start, end] of _inkCompareWords(oldText, newText).cut) {
    parent.appendChild(document.createTextNode(oldText.slice(at, start)));
    const cut = document.createElement("del");
    cut.textContent = oldText.slice(start, end);
    parent.appendChild(cut);
    at = end;
  }
  parent.appendChild(document.createTextNode(oldText.slice(at)));
}

/** Khoảng chữ [start, end) của một đoạn, tính qua mọi nút chữ bên trong; null khi không có. */
function _inkRange(el, start, end) {
  const range = document.createRange();
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  let at = 0;
  let hasStart = false;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const next = at + node.data.length;
    if (!hasStart && start < next) {
      range.setStart(node, start - at);
      hasStart = true;
    }
    if (hasStart && end <= next) {
      range.setEnd(node, end - at);
      return range;
    }
    at = next;
  }
  return null;
}

/**
 * Mực của một tờ giấy. host: phần tử chứa các đoạn .para theo thứ tự.
 * listUnsaved(): các đoạn khác bản đã lưu, [{key, before, after, isMoved(chữ)}]; indexOfKey(key): đoạn ấy đang ở hàng nào.
 */
function _createPaperInk(host, { listUnsaved, indexOfKey }) {
  const canPaint = Boolean(globalThis.CSS?.highlights) && typeof Highlight === "function";
  const compared = new WeakMap();
  let fresh = [];
  let drying = [];
  let waitTimer = null;
  let dryTimer = null;
  let endRewrite = null;

  const rowOf = (mark) => host.children[indexOfKey(mark.key)];
  const paint = (name, marks) => {
    const ranges = marks.flatMap((mark) => {
      const el = rowOf(mark)?.querySelector(".para-p");
      if (!el || el.textContent !== mark.after) return [];
      return mark.spans.map(([start, end]) => _inkRange(el, start, end)).filter(Boolean);
    });
    if (ranges.length) CSS.highlights.set(name, new Highlight(...ranges));
    else CSS.highlights.delete(name);
  };
  const readFresh = () =>
    listUnsaved().map(({ key, before, after, isMoved }) => {
      let hit = compared.get(key);
      if (!hit || hit.before !== before || hit.after !== after) {
        const spans = _inkCompareWords(before, after).added.filter(([start, end]) => !isMoved(after.slice(start, end)));
        hit = { key, before, after, spans };
        compared.set(key, hit);
      }
      return hit;
    });

  /** Tô lại theo chữ đang có; gọi ngay sau khi vẽ lại các đoạn. */
  const refresh = () => {
    clearTimeout(waitTimer);
    if (!canPaint || !host.isConnected) return;
    fresh = readFresh();
    paint("ink-fresh", fresh);
    paint("ink-drying", drying);
  };

  /** Vừa gõ: đợi ngừng tay rồi mới tô. */
  const touch = () => {
    if (!canPaint) return;
    if (endRewrite) endRewrite();
    clearTimeout(waitTimer);
    waitTimer = setTimeout(refresh, _INK_WAIT_MS);
  };

  /** Vừa lưu: phần đã vào bản lưu thì khô dần về màu mực thường. */
  const dry = () => {
    if (!canPaint) return;
    const wasFresh = fresh;
    fresh = readFresh();
    drying = _isMotionEnabled() ? wasFresh.filter((mark) => !fresh.some((left) => left.key === mark.key)) : [];
    refresh();
    clearTimeout(dryTimer);
    host.classList.remove("is-drying");
    if (!drying.length) return;
    void host.offsetWidth; // cho hiệu ứng chạy lại từ đầu
    host.classList.add("is-drying");
    dryTimer = setTimeout(() => {
      host.classList.remove("is-drying");
      drying = [];
      paint("ink-drying", drying);
    }, _INK_DRY_MS);
  };

  /** Đang mở đoạn cũ để so: gạch chân chữ mới ở đoạn hiện nay. */
  const underline = (marks) => {
    if (canPaint) paint("ink-changed", marks);
  };

  /** AI vừa sửa xong: chữ cũ tan đi, chữ mới thấm lên, chỉ ở các đoạn đang thấy; gõ hay bấm là xong ngay. */
  const playRewrite = (marks) => {
    if (!canPaint || !_isMotionEnabled()) return;
    if (endRewrite) endRewrite();
    const inView = marks.filter((mark) => {
      const box = rowOf(mark)?.getBoundingClientRect();
      return box && box.bottom > 0 && box.top < window.innerHeight;
    });
    if (!inView.length) return;
    const ghosts = inView.map((mark) => {
      const ghost = document.createElement("div");
      ghost.className = "para-ghost";
      ghost.setAttribute("aria-hidden", "true");
      _inkAppendOldText(ghost, mark.before, mark.after);
      rowOf(mark).classList.add("is-rewritten");
      rowOf(mark).appendChild(ghost);
      return ghost;
    });
    host.classList.add("is-soaking");
    paint("ink-soaking", inView);
    const end = () => {
      clearTimeout(timer);
      endRewrite = null;
      for (const type of ["pointerdown", "keydown"]) document.removeEventListener(type, end, true);
      for (const ghost of ghosts) {
        ghost.parentElement?.classList.remove("is-rewritten");
        ghost.remove();
      }
      host.classList.remove("is-soaking");
      paint("ink-soaking", []);
    };
    const timer = setTimeout(end, _INK_REWRITE_MS);
    for (const type of ["pointerdown", "keydown"]) document.addEventListener(type, end, true);
    endRewrite = end;
  };

  return { refresh, touch, dry, underline, playRewrite };
}

/** Vào viết tập trung: dải tranh chìm xuống trước, xong thì gọi onDone; cancel() thì tranh về chỗ cũ.
 * null khi tắt hiệu ứng hoặc tranh không ở trên màn hình. */
function _sinkPicture(pageHead, onDone) {
  if (!_isMotionEnabled() || typeof pageHead.animate !== "function") return null;
  if (pageHead.getBoundingClientRect().bottom < 40) return null;
  const picture = [document.getElementById("landscape"), document.getElementById("landscape-still")].filter((el) => el && !el.hidden);
  const timing = { duration: 380, easing: "ease-in", fill: "forwards" };
  const moves = [
    ...picture.map((el) => el.animate([{ translate: "0 0", opacity: 1 }, { translate: "0 90px", opacity: 0 }], timing)),
    pageHead.animate([{ opacity: 1 }, { opacity: 0 }], timing),
  ];
  const cancel = () => moves.forEach((move) => move.cancel());
  Promise.all(moves.map((move) => move.finished)).then(
    () => {
      onDone();
      // Tranh đã được cất rồi mới bỏ hiệu ứng, cho khỏi nháy lại
      setTimeout(cancel, 300);
    },
    () => null
  );
  return { cancel };
}
