/* ==========================================================================
   reader.js — Trang đọc chương (#/chapters/{chapter_id}/read)
   ========================================================================== */

function _groupPartsByParagraph(parts) {
  const groups = [];
  let currentGroup = [];
  let currentParagraph = null;
  for (const part of parts) {
    const pIdx = part.paragraph_index;
    if (currentGroup.length === 0 || pIdx !== currentParagraph) {
      currentGroup = [part];
      groups.push(currentGroup);
      currentParagraph = pIdx;
    } else {
      currentGroup.push(part);
    }
  }
  return groups;
}

function _appendTextWithEmphasis(parent, text, emphasisSpans) {
  if (!text) {
    return;
  }
  if (!Array.isArray(emphasisSpans) || emphasisSpans.length === 0) {
    parent.appendChild(document.createTextNode(text));
    return;
  }
  const chars = Array.from(text);
  let cursor = 0;
  for (const span of emphasisSpans) {
    if (!Array.isArray(span) || span.length < 2) {
      continue;
    }
    const start = Math.max(cursor, Math.min(Number(span[0]), chars.length));
    const end = Math.max(start, Math.min(Number(span[1]), chars.length));
    if (start > cursor) {
      parent.appendChild(
        document.createTextNode(chars.slice(cursor, start).join(""))
      );
    }
    if (end > start) {
      const strong = document.createElement("strong");
      strong.textContent = chars.slice(start, end).join("");
      parent.appendChild(strong);
    }
    cursor = end;
  }
  if (cursor < chars.length) {
    parent.appendChild(document.createTextNode(chars.slice(cursor).join("")));
  }
}

const _HEX_COLOR_RE = /^#[0-9a-fA-F]{6}$/;

function _getReaderPresentation() {
  try {
    const raw = localStorage.getItem("novelapp_reader_presentation");
    if (raw === "plain" || raw === "vivid") {
      return raw;
    }
  } catch (e) {}
  return "vivid";
}

function _setReaderPresentation(val) {
  try {
    localStorage.setItem(
      "novelapp_reader_presentation",
      val === "plain" ? "plain" : "vivid"
    );
  } catch (e) {}
}

function _getDialogueColor() {
  try {
    const raw = localStorage.getItem("novelapp_dialogue_color");
    if (raw === "off" || raw === "on") {
      return raw;
    }
  } catch (e) {}
  return "on";
}

function _setDialogueColor(val) {
  try {
    localStorage.setItem(
      "novelapp_dialogue_color",
      val === "off" ? "off" : "on"
    );
  } catch (e) {}
}

function _getSpeakerMargin() {
  try {
    const raw = localStorage.getItem("novelapp_speaker_margin");
    if (raw === "on" || raw === "off") {
      return raw;
    }
  } catch (e) {}
  return "off";
}

function _setSpeakerMargin(val) {
  try {
    localStorage.setItem(
      "novelapp_speaker_margin",
      val === "on" ? "on" : "off"
    );
  } catch (e) {}
}

function _buildSpeakerColorCss(characters) {
  if (!Array.isArray(characters)) {
    return "";
  }
  const rules = [];
  for (const c of characters) {
    if (!c || !c.dialogue_colors || typeof c.dialogue_colors !== "object") {
      continue;
    }
    const id = c.id;
    if (!Number.isInteger(id) || id <= 0) {
      continue;
    }
    const light = c.dialogue_colors.light;
    const dark = c.dialogue_colors.dark;
    if (typeof light !== "string" || !_HEX_COLOR_RE.test(light)) {
      continue;
    }
    if (typeof dark !== "string" || !_HEX_COLOR_RE.test(dark)) {
      continue;
    }
    // Ô màu có sẵn thì lấy ở tokens.css; sắc tùy ý và mã tác giả tự chỉnh thì theo dữ liệu nhân vật
    const slot = Number.isInteger(c.dialogue_color_slot) ? c.dialogue_color_slot : null;
    const lightInk = slot && !c.dialogue_color_light ? `var(--sp-c${slot})` : light;
    const darkInk = slot && !c.dialogue_color_dark ? `var(--sp-c${slot})` : dark;

    const names = `.rd-paper:not(.colors-off) :is(.mg-who, .reader-speaker-chip)[data-speaker-id="${id}"]`;
    rules.push(`:root:not([data-theme="dark"]) ${names} { color: ${lightInk}; }`);
    rules.push(`[data-theme="dark"] ${names} { color: ${darkInk}; }`);

    rules.push(
      `:root:not([data-theme="dark"]) .reader-prose.is-colored .reader-dialogue[data-speaker-id="${id}"]:not(.is-dimmed) { color: ${lightInk}; }`
    );
    rules.push(
      `[data-theme="dark"] .reader-prose.is-colored .reader-dialogue[data-speaker-id="${id}"]:not(.is-dimmed) { color: ${darkInk}; }`
    );
    rules.push(
      `:root:not([data-theme="dark"]) .reader-speaker-dot[data-speaker-id="${id}"] { background-color: ${lightInk}; }`
    );
    rules.push(
      `[data-theme="dark"] .reader-speaker-dot[data-speaker-id="${id}"] { background-color: ${darkInk}; }`
    );
  }
  return rules.join("\n");
}

function _getEligibleSpeakers(parts, speakerByIndex, charactersById) {
  const seenIds = new Set();
  const eligible = [];
  if (!Array.isArray(parts) || !speakerByIndex || !charactersById) {
    return eligible;
  }
  for (const part of parts) {
    if (
      part &&
      part.text_part === "dialogue" &&
      part.dialogue_index !== null &&
      part.dialogue_index !== undefined
    ) {
      const sId = speakerByIndex.get(part.dialogue_index);
      if (sId !== undefined && sId !== null && !seenIds.has(sId)) {
        const char = charactersById.get(sId);
        if (char && char.dialogue_colors) {
          seenIds.add(sId);
          eligible.push(char);
        }
      }
    }
  }
  return eligible;
}

function _rdMsg(key, params, fallbackTitle, fallbackBody) {
  if (typeof _uiGetMessage === "function") {
    return _uiGetMessage(key, params || {});
  }
  return { title: fallbackTitle || "", body: fallbackBody || "" };
}

function _rdInfoBtn(infoKey, fallbackName) {
  return typeof _uiCreateInfoButton === "function"
    ? _uiCreateInfoButton(infoKey, fallbackName)
    : null;
}

/** Tải cả sách, ở cuối mục lục. */
function _buildBookExportLinks(bookId) {
  const box = document.createElement("div");
  box.className = "rd-toc-export";
  for (const [format, label] of [["txt", "Tải cả sách (TXT)"], ["md", "Tải cả sách (Markdown)"]]) {
    const link = document.createElement("a");
    link.className = "btn btn-sm";
    link.href = `/api/books/${bookId}/export?export_format=${format}`;
    link.setAttribute("download", "");
    link.appendChild(_uiCreateIcon("i-download", "ic ic-sm"));
    link.appendChild(document.createTextNode(label));
    box.appendChild(link);
  }
  return box;
}

function _renderReaderProse(proseDiv, parts, loadError, view) {
  const isPlain = Boolean(view && (typeof view === "boolean" ? view : view.isPlain));
  proseDiv.replaceChildren();
  proseDiv.classList.toggle("is-plain", isPlain);
  if (isPlain) {
    proseDiv.classList.remove("is-colored");
  } else {
    proseDiv.classList.toggle("is-colored", Boolean(view && view.colorOn));
  }

  if (loadError) {
    const errMsg = _rdMsg(
      "rd_load_failed",
      null,
      "Chưa tải được chữ của chương.",
      "Tải lại; nếu vẫn không được, kiểm tra cửa sổ chạy app còn mở không."
    );
    if (typeof _uiRenderMessage === "function") {
      proseDiv.appendChild(
        _uiRenderMessage({
          kind: "err",
          title: errMsg.title,
          body: errMsg.body,
          buttonLabel: errMsg.button || "Tải lại",
          onButton: () => {
            if (view && typeof view.onReload === "function") view.onReload();
          },
        })
      );
    } else {
      const errP = document.createElement("p");
      errP.className = "form-hint";
      errP.textContent = errMsg.title;
      proseDiv.appendChild(errP);
    }
    return;
  }

  if (!parts || parts.length === 0) {
    const empMsg = _rdMsg(
      "rd_empty",
      null,
      "Chương này chưa có chữ.",
      "Viết hay cho AI viết ở trang viết."
    );
    if (typeof _uiRenderEmpty === "function") {
      proseDiv.appendChild(
        _uiRenderEmpty({
          picture: "mountain",
          title: empMsg.title,
          body: empMsg.body,
          buttonLabel: empMsg.button || "Mở trang viết",
          onButton: () => {
            if (view && view.chapterId) navigateTo(`#/chapters/${view.chapterId}/edit`);
          },
        })
      );
    } else {
      const emptyP = document.createElement("p");
      emptyP.className = "form-hint";
      emptyP.textContent = empMsg.title;
      proseDiv.appendChild(emptyP);
    }
    return;
  }

  const _appendMargin = (p, group) => {
    if (!view?.marginOn) return;
    const pSpeakers = [];
    for (const part of group) {
      if (part.text_part !== "dialogue" || part.dialogue_index == null) continue;
      const id = view.speakerByIndex?.get(part.dialogue_index);
      const ch = view.charactersById?.get(id);
      if (ch?.name && !pSpeakers.includes(ch)) pSpeakers.push(ch);
    }
    if (pSpeakers.length > 0) {
      p.classList.add("has-margin-name");
      p.setAttribute("data-margin-name", pSpeakers.map((ch) => ch.name).join(" · "));
      const mg = document.createElement("span");
      mg.className = "mg";
      for (const ch of pSpeakers) {
        const spBtn = document.createElement("button");
        spBtn.type = "button";
        spBtn.className = "mg-who";
        spBtn.setAttribute("data-speaker-id", String(ch.id));
        spBtn.appendChild(document.createTextNode(ch.name || ""));
        spBtn.addEventListener("click", () => {
          if (typeof view.onToggleFocusSpeaker === "function") {
            view.onToggleFocusSpeaker(ch.id);
          }
        });
        mg.appendChild(spBtn);
      }
      p.insertBefore(mg, p.firstChild);
    }
  };

  const groups = _groupPartsByParagraph(parts);
  const looks = isPlain ? [] : _lookAtGroups(groups);
  const breakTotal = parts.filter((part) => part.text_part === "outside_story" && part.text === "***").length;
  const openingAt = groups.findIndex((group) => group[0].text_part !== "outside_story");
  const arrivals = [];
  let breakCount = 0;
  for (const [i, group] of groups.entries()) {
    const first = group[0];
    const look = looks[i];
    if (isPlain) {
      if (group.length === 1 && first.text_part === "outside_story" && first.text === "***") {
        const brkP = document.createElement("p");
        brkP.className = "reader-plain-break rp";
        brkP.textContent = "***";
        proseDiv.appendChild(brkP);
        continue;
      }
      if (group.length === 1 && first.text_part === "written_text") {
        const wrP = document.createElement("p");
        wrP.className = "reader-plain-written rp";
        wrP.textContent = first.text || "";
        proseDiv.appendChild(wrP);
        continue;
      }
      const p = document.createElement("p");
      p.className = "rp";
      for (const part of group) {
        p.appendChild(document.createTextNode(part.text || ""));
      }
      _appendMargin(p, group);
      proseDiv.appendChild(p);
      continue;
    }

    if (group.length === 1 && first.text_part === "outside_story") {
      if (first.text === "***") {
        breakCount += 1;
        const sceneBreak = _createSceneBreakNode(breakCount / (breakTotal + 1));
        proseDiv.appendChild(sceneBreak);
        arrivals.push([i, sceneBreak]);
      } else {
        const subH = document.createElement("h3");
        subH.className = "reader-subheading";
        subH.textContent = first.text || "";
        proseDiv.appendChild(subH);
      }
      continue;
    }

    if (group.length === 1 && first.text_part === "written_text") {
      const writtenDiv = document.createElement("div");
      writtenDiv.className = "reader-written rp";
      _dressReaderWritten(writtenDiv, first.text || "", look);
      proseDiv.appendChild(writtenDiv);
      arrivals.push([i, writtenDiv]);
      continue;
    }

    const p = document.createElement("p");
    p.className = "rp";
    if (look?.type === "thought") p.classList.add("look-thought");
    // Chữ cái đầu chương cao ba dòng, nên đoạn mở phải đủ dài
    const isOpening = i === openingAt && first.text_part === "narration" && first.text.length > 240 && /^\p{L}/u.test(first.text);
    if (isOpening) p.classList.add("is-opening");
    if (look || isOpening) arrivals.push([i, p]);
    for (const [k, part] of group.entries()) {
      const span = document.createElement("span");
      if (part.text_part === "dialogue") {
        span.className = "reader-dialogue say";
        const voice = look?.voices?.[k];
        if (voice) span.classList.add(`voice-${voice}`);
        if (voice === "phone") span.appendChild(_lookPhoneMark());
        if (part.dialogue_index !== null && part.dialogue_index !== undefined) {
          const dIdx = part.dialogue_index;
          span.setAttribute("data-dialogue-index", String(dIdx));
          const speakerId =
            view && view.speakerByIndex ? view.speakerByIndex.get(dIdx) : undefined;
          if (speakerId !== undefined && speakerId !== null) {
            span.setAttribute("data-speaker-id", String(speakerId));
          }
          if (view && view.focusId !== null && view.focusId !== undefined) {
            if (speakerId !== view.focusId) {
              span.classList.add("is-dimmed");
            }
          }
          if (view && view.canEditSpeaker) {
            span.setAttribute("tabindex", "0");
            span.setAttribute("role", "button");
            span.setAttribute("aria-haspopup", "dialog");
            const openHandler = () => {
              if (view.onOpenSpeakerPopover) {
                view.onOpenSpeakerPopover(dIdx, span);
              }
            };
            span.addEventListener("click", openHandler);
            span.addEventListener("keydown", (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                openHandler();
              }
            });
          }
        }
      } else if (part.text_part === "thought") {
        span.className = "reader-thought th";
      } else {
        span.className = "reader-narration";
      }
      // Lời hệ thống hiện như chữ thường, giữ ngoặc vuông của bản thảo cho biết đâu là lời hệ thống
      const isSystem = part.text_part === "system_text";
      if (isSystem) span.appendChild(document.createTextNode("["));
      _appendTextWithEmphasis(span, part.text || "", part.emphasis_spans);
      if (isSystem) span.appendChild(document.createTextNode("]"));
      p.appendChild(span);
    }

    _appendMargin(p, group);
    proseDiv.appendChild(p);
  }
  if (view?.seenRows) _watchReaderArrivals(arrivals, view.seenRows);
}

async function renderReaderScreen(container, chapterId) {
  if (!_keepOldScreen(container)) container.replaceChildren();
  const routeToken = _uiGetRouteToken();

  let chapter;
  try {
    chapter = await callApi(`/api/chapters/${chapterId}`);
  } catch (err) {
    if (_uiGetRouteToken() !== routeToken) return;
    _uiShowScreenError(container, err, "chương này", () => renderReaderScreen(container, chapterId));
    return;
  }
  if (_uiGetRouteToken() === routeToken) _writeCurrentBookId(chapter.book_id);

  let bookChapters = [];
  let bookOverview = null;
  try {
    const [rawChapters, ovRes] = await Promise.all([
      callApi(`/api/books/${chapter.book_id}/chapters`),
      callApi(`/api/books/${chapter.book_id}/overview`, { silentError: true }).catch(() => null),
    ]);
    bookChapters = (rawChapters || []).filter((c) => c.deleted === 0);
    bookOverview = ovRes && typeof ovRes === "object" ? ovRes : null;
    if (bookOverview && _uiGetRouteToken() === routeToken) _refreshBookRailOverview(chapter.book_id, bookOverview);
  } catch (_e) {
    bookChapters = [];
  }

  const currentIdx = bookChapters.findIndex((c) => c.id === chapter.id);
  let prevChapter = null;
  let nextChapter = null;
  if (currentIdx >= 0) {
    if (currentIdx > 0) prevChapter = bookChapters[currentIdx - 1];
    if (currentIdx < bookChapters.length - 1) nextChapter = bookChapters[currentIdx + 1];
  } else {
    for (const c of bookChapters) {
      if (c.number < chapter.number) prevChapter = c;
      else if (c.number > chapter.number && !nextChapter) nextChapter = c;
    }
  }

  let parts = [];
  let loadError = false;
  try {
    const rawParts = await callApi(`/api/chapters/${chapterId}/text_parts`);
    parts = Array.isArray(rawParts) ? rawParts : [];
  } catch (_e) {
    loadError = true;
    parts = [];
  }

  const chapterVersionId = chapter.current_chapter_version_id || null;
  const canEditSpeaker = chapterVersionId !== null;

  let rawSpeakers = [];
  if (chapterVersionId) {
    try {
      rawSpeakers = await callApi(
        `/api/chapter_versions/${chapterVersionId}/dialogue_speakers`,
        { silentError: true }
      );
      if (!Array.isArray(rawSpeakers)) rawSpeakers = [];
    } catch (_e) {
      rawSpeakers = [];
    }
  }

  let rawCharacters = [];
  try {
    rawCharacters = await callApi(`/api/books/${chapter.book_id}/characters`, {
      silentError: true,
    });
    if (!Array.isArray(rawCharacters)) rawCharacters = [];
  } catch (_e) {
    rawCharacters = [];
  }

  const charactersById = new Map();
  for (const c of rawCharacters) {
    if (c && c.id !== undefined && c.id !== null) {
      charactersById.set(c.id, c);
    }
  }

  const speakerByIndex = new Map();
  for (const item of rawSpeakers) {
    if (
      item &&
      item.dialogue_index !== null &&
      item.dialogue_index !== undefined &&
      item.character_id !== null &&
      item.character_id !== undefined &&
      charactersById.has(item.character_id)
    ) {
      speakerByIndex.set(item.dialogue_index, item.character_id);
    }
  }

  const styleEl = document.createElement("style");
  styleEl.id = "reader-speaker-colors";
  styleEl.textContent = _buildSpeakerColorCss(rawCharacters);

  updateTopbar({
    visible: true,
    title: `Chương ${chapter.number} · ${chapter.title}`,
    backHash: `#/books/${chapter.book_id}`,
  });

  if (typeof _applyReaderTypography === "function") {
    _applyReaderTypography();
  }
  let fontSize = typeof getReaderFontSize === "function" ? getReaderFontSize() : 18;
  let lineHeightKey =
    typeof _getReaderLineHeight === "function" ? _getReaderLineHeight() : "normal";
  let widthKey = typeof _getReaderWidth === "function" ? _getReaderWidth() : "medium";

  const forcedColorsActive =
    typeof window !== "undefined" &&
    window.matchMedia &&
    window.matchMedia("(forced-colors: active)").matches;

  let isPlain = _getReaderPresentation() === "plain";
  let colorOn = _getDialogueColor() === "on";
  let marginOn = forcedColorsActive ? true : _getSpeakerMargin() === "on";
  let focusId = null;
  const seenRows = new Set();
  let activePopover = null;
  let activeRdSetPanel = null;
  let activeRdSetKeyCleanup = null;

  const shell = document.createElement("div");
  shell.className = "w-screen rd-screen";
  const grid = document.createElement("div");
  grid.className = "w-grid";
  _applyWritingPaneWidths(_readWritingPaneWidths());

  const { chapCol } = _buildChapterToc({
    chapterId: chapter.id,
    mode: "read",
    getTitle: () => chapter.title,
    bookOverview,
    bookChapters,
    bottomNode: _buildBookExportLinks(chapter.book_id),
  });

  const switchToWriting = () =>
    _switchWriteRead(chapterId, "edit", { at: _getPlaceInView(getProseRows(), stickyTop) });

  // Tranh đầu chương
  const headingText = _uiGetMessage("ed_chapter_head", { n: chapter.number, title: chapter.title || "" }).title;
  const backHash = _readerBackHash || `#/books/${chapter.book_id}`;
  const goBack = () => {
    if (backHash === `#/chapters/${chapterId}/edit`) switchToWriting();
    else navigateTo(backHash);
  };
  const pageHeadEl = _uiRenderPageHead({
    crumbs: [
      { label: "Quay lại", href: backHash, onClick: goBack },
      { label: "Tủ sách", href: "#/shelf", onClick: () => navigateTo("#/shelf") },
      {
        label: bookOverview?.book?.title || "Sách",
        href: `#/books/${chapter.book_id}`,
        onClick: () => navigateTo(`#/books/${chapter.book_id}`),
      },
    ],
    title: chapter.title,
  });
  const overviewRow = bookOverview?.chapters?.find((c) => Number(c.id) === Number(chapter.id));
  const metaLine = document.createElement("p");
  metaLine.className = "ch-meta";
  metaLine.textContent = `Chương ${chapter.number}${
    overviewRow?.word_count ? ` · ${_uiGetMessage("w_words", { k: _uiFmtInt(overviewRow.word_count) }).title}` : ""
  }`;
  pageHeadEl.appendChild(metaLine);
  _setChapterLandscape(pageHeadEl, chapter, bookOverview);

  // Thanh công cụ: cùng chỗ với trang viết
  const stickyTop = document.createElement("div");
  stickyTop.className = "ed-top";
  const toolbar = document.createElement("div");
  toolbar.className = "ed-bar rd-bar";
  stickyTop.appendChild(toolbar);

  const tocBtn = document.createElement("button");
  tocBtn.type = "button";
  tocBtn.className = "btn";
  tocBtn.setAttribute("aria-expanded", "false");
  _setBarButton(tocBtn, "i-menu", "Mục lục");
  const setTocOpen = _bindTocToggle(tocBtn, grid, chapCol);

  const barTitle = document.createElement("span");
  barTitle.className = "bar-title";
  barTitle.textContent = headingText;
  _showBarTitleWhenGone(toolbar, pageHeadEl.querySelector("h1"));

  const barSpacer = document.createElement("span");
  barSpacer.className = "spacer";

  // Nút "Aa" mở ô Chữ đọc
  const aaBtn = document.createElement("button");
  aaBtn.type = "button";
  aaBtn.className = "btn aa-btn";
  aaBtn.title = "Chữ đọc";
  aaBtn.setAttribute("aria-expanded", "false");
  aaBtn.setAttribute("aria-haspopup", "dialog");
  const aaSign = document.createElement("b");
  aaSign.textContent = "Aa";
  const aaLabel = document.createElement("span");
  aaLabel.className = "bar-label";
  aaLabel.textContent = " Chữ đọc";
  aaBtn.appendChild(aaSign);
  aaBtn.appendChild(aaLabel);

  // Các khối chữ đang hiện, theo vị trí ký tự trong bản chữ gốc
  const getProseRows = () =>
    _groupPartsByParagraph(parts).map((group, i) => ({
      el: proseDiv.children[i],
      start: group[0].start_offset,
      end: group[group.length - 1].end_offset,
    }));

  // Đổi cách hiện chữ thì đoạn đang đọc đứng yên trên màn hình
  const keepParagraphStill = (change) => {
    const topOf = (i) => proseDiv.children[i].getBoundingClientRect().top;
    const line = stickyTop.getBoundingClientRect().bottom;
    const i = parts.length
      ? Array.from(proseDiv.children).findIndex((el) => el.getBoundingClientRect().bottom > line)
      : -1;
    const before = i < 0 ? 0 : topOf(i);
    change();
    if (i >= 0) window.scrollBy({ top: topOf(i) - before, behavior: "instant" });
  };

  const closeRdSetPanel = (returnFocus = false) => {
    if (activeRdSetKeyCleanup) {
      activeRdSetKeyCleanup();
      activeRdSetKeyCleanup = null;
    }
    if (activeRdSetPanel && activeRdSetPanel.parentNode) {
      activeRdSetPanel.parentNode.removeChild(activeRdSetPanel);
    }
    activeRdSetPanel = null;
    aaBtn.setAttribute("aria-expanded", "false");
    if (returnFocus && typeof aaBtn.focus === "function") aaBtn.focus();
  };

  aaBtn.addEventListener("click", () => {
    if (activeRdSetPanel) {
      closeRdSetPanel(false);
      return;
    }
    const panel = document.createElement("div");
    panel.className = "rd-set";
    panel.id = "rd-setp";
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", "Chữ đọc");

    const head = document.createElement("div");
    head.className = "f-label";
    const hTxt = document.createElement("span");
    hTxt.className = "label-sm";
    hTxt.textContent = "Chữ";
    head.appendChild(hTxt);
    const hInfo = _rdInfoBtn("rd_set", "Chữ đọc");
    if (hInfo) head.appendChild(hInfo);
    panel.appendChild(head);

    // Cỡ chữ (15..24, bước 1)
    const sizeRow = document.createElement("div");
    sizeRow.className = "row";
    const sizeLbl = document.createElement("span");
    sizeLbl.className = "f-label";
    sizeLbl.appendChild(document.createTextNode("Cỡ chữ "));
    const sInfo = _rdInfoBtn("rd_size", "Cỡ chữ");
    if (sInfo) sizeLbl.appendChild(sInfo);
    const stepper = document.createElement("span");
    stepper.className = "stepper";
    const minusBtn = document.createElement("button");
    minusBtn.type = "button";
    minusBtn.className = "btn btn-sm btn-icon";
    minusBtn.setAttribute("aria-label", "Nhỏ hơn");
    minusBtn.textContent = "−";
    const sizeVal = document.createElement("b");
    sizeVal.id = "rd-size-v";
    sizeVal.textContent = `${fontSize} px`;
    const plusBtn = document.createElement("button");
    plusBtn.type = "button";
    plusBtn.className = "btn btn-sm btn-icon";
    plusBtn.setAttribute("aria-label", "Lớn hơn");
    plusBtn.textContent = "+";
    const syncSizeButtons = () => {
      sizeVal.textContent = `${fontSize} px`;
      minusBtn.disabled = fontSize <= 15;
      plusBtn.disabled = fontSize >= 24;
    };
    syncSizeButtons();
    minusBtn.addEventListener("click", () => {
      keepParagraphStill(() => {
        fontSize = setReaderFontSize(fontSize - 1);
      });
      syncSizeButtons();
    });
    plusBtn.addEventListener("click", () => {
      keepParagraphStill(() => {
        fontSize = setReaderFontSize(fontSize + 1);
      });
      syncSizeButtons();
    });
    stepper.appendChild(minusBtn);
    stepper.appendChild(sizeVal);
    stepper.appendChild(plusBtn);
    sizeRow.appendChild(sizeLbl);
    sizeRow.appendChild(stepper);
    panel.appendChild(sizeRow);

    // Khoảng cách dòng
    const lhRow = document.createElement("div");
    lhRow.className = "row";
    const lhLbl = document.createElement("span");
    lhLbl.className = "f-label";
    lhLbl.appendChild(document.createTextNode("Khoảng cách dòng "));
    const lhInfo = _rdInfoBtn("rd_lh", "Khoảng cách dòng");
    if (lhInfo) lhLbl.appendChild(lhInfo);
    const lhSeg = document.createElement("div");
    lhSeg.className = "seg";
    lhSeg.setAttribute("role", "group");
    lhSeg.setAttribute("aria-label", "Khoảng cách dòng");
    [
      ["tight", "Khít"],
      ["normal", "Vừa"],
      ["loose", "Thoáng"],
    ].forEach(([key, label]) => {
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("aria-pressed", lineHeightKey === key ? "true" : "false");
      b.textContent = label;
      b.addEventListener("click", () => {
        keepParagraphStill(() => {
          lineHeightKey = _setReaderLineHeight(key);
        });
        lhSeg.querySelectorAll("button").forEach((x, idx) => {
          const k = ["tight", "normal", "loose"][idx];
          x.setAttribute("aria-pressed", lineHeightKey === k ? "true" : "false");
        });
      });
      lhSeg.appendChild(b);
    });
    lhRow.appendChild(lhLbl);
    lhRow.appendChild(lhSeg);
    panel.appendChild(lhRow);

    // Bề rộng trang
    const wRow = document.createElement("div");
    wRow.className = "row";
    const wLbl = document.createElement("span");
    wLbl.className = "f-label";
    wLbl.appendChild(document.createTextNode("Bề rộng trang "));
    const wInfo = _rdInfoBtn("rd_width", "Bề rộng trang");
    if (wInfo) wLbl.appendChild(wInfo);
    const wSeg = document.createElement("div");
    wSeg.className = "seg";
    wSeg.setAttribute("role", "group");
    wSeg.setAttribute("aria-label", "Bề rộng trang");
    [
      ["narrow", "Hẹp"],
      ["medium", "Vừa"],
      ["wide", "Rộng"],
    ].forEach(([key, label]) => {
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("aria-pressed", widthKey === key ? "true" : "false");
      b.textContent = label;
      b.addEventListener("click", () => {
        keepParagraphStill(() => {
          widthKey = _setReaderWidth(key);
        });
        wSeg.querySelectorAll("button").forEach((x, idx) => {
          const k = ["narrow", "medium", "wide"][idx];
          x.setAttribute("aria-pressed", widthKey === k ? "true" : "false");
        });
      });
      wSeg.appendChild(b);
    });
    wRow.appendChild(wLbl);
    wRow.appendChild(wSeg);
    panel.appendChild(wRow);

    const talkHead = document.createElement("div");
    talkHead.className = "label-sm rd-set-h";
    talkHead.textContent = "Lời thoại";
    panel.appendChild(talkHead);
    panel.appendChild(presRow);
    panel.appendChild(colorRow);
    panel.appendChild(marginRow);

    const browserNote = document.createElement("p");
    browserNote.className = "muted rd-note";
    browserNote.textContent = _rdMsg(
      "rd_only_browser",
      null,
      "Chỉ lưu cho trình duyệt này."
    ).title;
    panel.appendChild(browserNote);

    document.body.appendChild(panel);
    if (typeof _uiPlaceFloating === "function") {
      _uiPlaceFloating(panel, aaBtn, true);
    }
    aaBtn.setAttribute("aria-expanded", "true");
    activeRdSetPanel = panel;
    const onKey = (ev) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        closeRdSetPanel(true);
      }
    };
    const onDown = (ev) => {
      if (!panel.contains(ev.target) && !aaBtn.contains(ev.target)) {
        const pop = document.getElementById("ui-pop");
        if (pop && pop.contains(ev.target)) return;
        closeRdSetPanel(false);
      }
    };
    const onLeave = () => closeRdSetPanel(false);
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    window.addEventListener("hashchange", onLeave);
    activeRdSetKeyCleanup = () => {
      window.removeEventListener("hashchange", onLeave);
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
    minusBtn.focus();
  });

  // Trình bày: Sinh động / Chữ trơn
  const presSeg = document.createElement("div");
  presSeg.className = "seg";
  presSeg.setAttribute("role", "group");
  presSeg.setAttribute("aria-label", "Trình bày");

  const btnVivid = document.createElement("button");
  btnVivid.type = "button";
  btnVivid.setAttribute("aria-pressed", String(!isPlain));
  btnVivid.textContent = "Sinh động";

  const btnPlain = document.createElement("button");
  btnPlain.type = "button";
  btnPlain.setAttribute("aria-pressed", String(isPlain));
  btnPlain.textContent = "Chữ trơn";

  presSeg.appendChild(btnVivid);
  presSeg.appendChild(btnPlain);

  const presRow = document.createElement("div");
  presRow.className = "row";
  const presLabel = document.createElement("span");
  presLabel.className = "f-label";
  presLabel.textContent = "Trình bày";
  presRow.appendChild(presLabel);
  presRow.appendChild(presSeg);

  // Mỗi công tắc một hàng, lý do khóa nằm ngay dưới
  const makeSwitchRow = (sw) => {
    const row = document.createElement("div");
    row.className = "row";
    const why = document.createElement("small");
    why.className = "locked-why";
    row.appendChild(sw);
    row.appendChild(why);
    return { row, why };
  };

  // Công tắc Màu lời thoại
  const colorSw = document.createElement("button");
  colorSw.type = "button";
  colorSw.className = "switch";
  colorSw.setAttribute("role", "switch");
  const colorTrack = document.createElement("span");
  colorTrack.className = "track";
  const colorStateSpan = document.createElement("span");
  colorStateSpan.className = "state";
  colorSw.appendChild(colorTrack);
  colorSw.appendChild(document.createTextNode("Màu lời thoại"));
  colorSw.appendChild(colorStateSpan);
  const { row: colorRow, why: colorWhy } = makeSwitchRow(colorSw);

  // Công tắc Tên bên lề
  const marginSw = document.createElement("button");
  marginSw.type = "button";
  marginSw.className = "switch";
  marginSw.setAttribute("role", "switch");
  const marginTrack = document.createElement("span");
  marginTrack.className = "track";
  const marginStateSpan = document.createElement("span");
  marginStateSpan.className = "state";
  marginSw.appendChild(marginTrack);
  marginSw.appendChild(document.createTextNode("Tên bên lề"));
  marginSw.appendChild(marginStateSpan);
  const { row: marginRow, why: marginWhy } = makeSwitchRow(marginSw);

  const syncSwitches = () => {
    colorSw.setAttribute("aria-checked", colorOn && !isPlain ? "true" : "false");
    colorStateSpan.textContent = colorOn && !isPlain ? "Bật" : "Tắt";
    if (isPlain) colorSw.setAttribute("aria-disabled", "true");
    else colorSw.removeAttribute("aria-disabled");
    colorWhy.textContent = isPlain ? _rdMsg("rd_plain_no_color").title : "";

    marginSw.setAttribute("aria-checked", marginOn ? "true" : "false");
    marginStateSpan.textContent = marginOn ? "Bật" : "Tắt";
    if (forcedColorsActive) marginSw.setAttribute("aria-disabled", "true");
    marginWhy.textContent = forcedColorsActive ? _rdMsg("rd_margin_locked").title : "";
  };
  syncSwitches();

  colorSw.addEventListener("click", () => {
    if (isPlain) {
      showToast(
        _rdMsg(
          "rd_plain_no_color",
          null,
          "Kiểu Chữ trơn không tô màu lời thoại. Chọn Sinh động để bật."
        ).title
      );
      return;
    }
    colorOn = !colorOn;
    _setDialogueColor(colorOn ? "on" : "off");
    syncSwitches();
    keepParagraphStill(rerenderSpeakersAndProse);
  });

  marginSw.addEventListener("click", () => {
    if (forcedColorsActive) {
      showToast(
        _rdMsg(
          "rd_margin_locked",
          null,
          "Tên bên lề luôn bật khi máy đang ở chế độ tương phản cao."
        ).title
      );
      return;
    }
    marginOn = !marginOn;
    _setSpeakerMargin(marginOn ? "on" : "off");
    syncSwitches();
    keepParagraphStill(rerenderSpeakersAndProse);
  });

  const moreBtn = document.createElement("button");
  moreBtn.type = "button";
  moreBtn.className = "btn btn-icon";
  moreBtn.setAttribute("aria-label", "Thêm việc với chương");
  moreBtn.setAttribute("aria-haspopup", "menu");
  if (typeof _uiCreateIcon === "function") moreBtn.appendChild(_uiCreateIcon("i-more", "ic"));
  moreBtn.addEventListener("click", () => {
    if (typeof _uiOpenMenu !== "function") return;
    _uiOpenMenu(moreBtn, [
      {
        label: "Tải chương (TXT)",
        hint: _uiGetMessage("ed_export_saved").title,
        icon: "i-download",
        onClick: () => {
          window.location.href = `/api/chapters/${chapterId}/export?export_format=txt`;
        },
      },
      {
        label: "Tải chương (Markdown)",
        hint: _uiGetMessage("ed_export_saved").title,
        icon: "i-download",
        onClick: () => {
          window.location.href = `/api/chapters/${chapterId}/export?export_format=md`;
        },
      },
    ]);
  });

  toolbar.appendChild(tocBtn);
  toolbar.appendChild(
    _buildWriteReadSwitch(chapterId, "read", () => ({ at: _getPlaceInView(getProseRows(), stickyTop) }))
  );
  toolbar.appendChild(barTitle);
  toolbar.appendChild(barSpacer);
  toolbar.appendChild(aaBtn);
  toolbar.appendChild(moreBtn);
  stickyTop.appendChild(_createReadingBoat());

  // Tờ giấy đọc .rd-paper
  const article = document.createElement("article");
  article.className = "rd-paper";

  article.setAttribute("aria-label", "Chữ của chương");

  let speakersDiv = null;
  const proseDiv = document.createElement("div");
  proseDiv.className = "reader-body reader-prose";
  article.appendChild(proseDiv);

  function closeActivePopover(returnFocus) {
    if (!activePopover) return;
    const pop = activePopover.el;
    const targetIdx = activePopover.dialogueIndex;
    if (activePopover.cleanup) activePopover.cleanup();
    if (pop && pop.parentNode) pop.parentNode.removeChild(pop);
    activePopover = null;
    if (returnFocus) {
      const span = proseDiv.querySelector(`.reader-dialogue[data-dialogue-index="${targetIdx}"]`);
      if (span) span.focus();
    }
  }

  function openSpeakerPopover(dialogueIndex, targetSpan) {
    if (activePopover && activePopover.dialogueIndex === dialogueIndex) {
      closeActivePopover(true);
      return;
    }
    closeActivePopover(false);

    const currentSpeakerId = speakerByIndex.has(dialogueIndex)
      ? speakerByIndex.get(dialogueIndex)
      : null;

    const pop = document.createElement("div");
    pop.className = "menu reader-speaker-popover";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", _rdMsg("rd_who_title", null, "Ai nói câu này?").title);

    const hdr = document.createElement("div");
    hdr.className = "rd-who-head";
    const tDiv = document.createElement("div");
    tDiv.className = "rd-who-t";
    tDiv.textContent = _rdMsg("rd_who_title", null, "Ai nói câu này?").title;
    const hDiv = document.createElement("div");
    hDiv.className = "muted rd-who-h";
    hDiv.textContent = _rdMsg("rd_who_hint", null, "Máy đoán, bạn sửa được.").title;
    hdr.appendChild(tDiv);
    hdr.appendChild(hDiv);
    pop.appendChild(hdr);

    const pick = async (charId) => {
      try {
        await callApi(
          `/api/chapter_versions/${chapterVersionId}/dialogue_speakers/${dialogueIndex}`,
          {
            method: "PUT",
            body: { character_id: charId },
          }
        );
        if (charId === null) {
          speakerByIndex.delete(dialogueIndex);
          showToast(
            _rdMsg("rd_who_cleared", null, "Đã để câu này là không rõ người nói.").title
          );
        } else {
          speakerByIndex.set(dialogueIndex, charId);
          const ch = charactersById.get(charId);
          showToast(
            _rdMsg(
              "rd_who_set",
              { name: (ch && ch.name) || "" },
              `Đã ghi câu này là của ${(ch && ch.name) || ""}.`
            ).title
          );
        }
        closeActivePopover(false);
        keepParagraphStill(rerenderSpeakersAndProse);
      } catch (_err) {
        // Lỗi đã hiện qua callApi
      }
    };

    rawCharacters.forEach((ch) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.setAttribute("role", "menuitemradio");
      btn.setAttribute("aria-checked", currentSpeakerId === ch.id ? "true" : "false");
      const dot = document.createElement("span");
      dot.className = "reader-speaker-dot";
      dot.setAttribute("data-speaker-id", String(ch.id));
      btn.appendChild(dot);
      btn.appendChild(document.createTextNode(ch.name || ""));
      btn.addEventListener("click", () => pick(ch.id));
      pop.appendChild(btn);
    });

    const unkBtn = document.createElement("button");
    unkBtn.type = "button";
    unkBtn.setAttribute("role", "menuitemradio");
    unkBtn.setAttribute("aria-checked", currentSpeakerId === null ? "true" : "false");
    unkBtn.textContent = _rdMsg("rd_who_unknown", null, "Không rõ").title;
    unkBtn.addEventListener("click", () => pick(null));
    pop.appendChild(unkBtn);

    document.body.appendChild(pop);
    if (typeof _uiPlaceFloating === "function") {
      _uiPlaceFloating(pop, targetSpan, false);
    }

    const onKey = (ev) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        closeActivePopover(true);
      }
    };
    const onDown = (ev) => {
      if (!pop.contains(ev.target) && !targetSpan.contains(ev.target)) {
        closeActivePopover(false);
      }
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    activePopover = {
      el: pop,
      dialogueIndex,
      cleanup: () => {
        document.removeEventListener("keydown", onKey);
        document.removeEventListener("mousedown", onDown);
      },
    };
    const firstBtn = pop.querySelector("button");
    if (firstBtn) firstBtn.focus();
  }

  // Chỉ đổi lớp trên chữ đang có, để lời người khác nhạt dần và nút vừa bấm vẫn được chọn
  function toggleFocusSpeaker(charId) {
    const chips = Array.from(speakersDiv ? speakersDiv.querySelectorAll(".reader-speaker-chip") : []);
    if (!chips.some((chip) => chip.getAttribute("data-speaker-id") === String(charId))) return;
    focusId = focusId === charId ? null : charId;
    article.classList.toggle("focus-who", focusId !== null);
    for (const chip of chips) {
      chip.setAttribute("aria-pressed", chip.getAttribute("data-speaker-id") === String(focusId) ? "true" : "false");
    }
    for (const say of proseDiv.querySelectorAll(".reader-dialogue")) {
      say.classList.toggle("is-dimmed", focusId !== null && say.getAttribute("data-speaker-id") !== String(focusId));
    }
  }

  function rerenderSpeakersAndProse() {
    if (activePopover) closeActivePopover(false);
    if (speakersDiv && speakersDiv.parentNode) {
      speakersDiv.parentNode.removeChild(speakersDiv);
      speakersDiv = null;
    }

    article.classList.toggle("plain", isPlain);
    article.classList.toggle("colors-off", isPlain || !colorOn);
    article.classList.toggle("names-on", marginOn);
    article.classList.toggle("focus-who", focusId !== null);

    if (!isPlain && colorOn) {
      const eligible = _getEligibleSpeakers(parts, speakerByIndex, charactersById);
      if (eligible.length > 0) {
        if (focusId !== null && !eligible.some((c) => c.id === focusId)) {
          focusId = null;
          article.classList.remove("focus-who");
        }
        speakersDiv = document.createElement("div");
        speakersDiv.className = "who-row";
        const labelSpan = document.createElement("span");
        labelSpan.textContent = "Ai đang nói";
        speakersDiv.appendChild(labelSpan);

        for (const ch of eligible) {
          const chipBtn = document.createElement("button");
          chipBtn.type = "button";
          chipBtn.className = "reader-speaker-chip";
          chipBtn.setAttribute("data-speaker-id", String(ch.id));
          chipBtn.setAttribute("aria-pressed", focusId === ch.id ? "true" : "false");
          chipBtn.appendChild(document.createTextNode(ch.name || ""));
          chipBtn.addEventListener("click", () => toggleFocusSpeaker(ch.id));
          speakersDiv.appendChild(chipBtn);
        }
        article.insertBefore(speakersDiv, proseDiv);
      } else {
        focusId = null;
        article.classList.remove("focus-who");
      }
    } else {
      focusId = null;
      article.classList.remove("focus-who");
    }

    _renderReaderProse(proseDiv, parts, loadError, {
      chapterId,
      isPlain,
      colorOn,
      marginOn,
      focusId,
      speakerByIndex,
      charactersById,
      canEditSpeaker,
      seenRows,
      onOpenSpeakerPopover: openSpeakerPopover,
      onToggleFocusSpeaker: toggleFocusSpeaker,
      onReload: () => renderReaderScreen(container, chapterId),
    });
  }

  function setPresentationMode(plainSelected) {
    isPlain = plainSelected;
    _setReaderPresentation(plainSelected ? "plain" : "vivid");
    btnVivid.setAttribute("aria-pressed", String(!plainSelected));
    btnPlain.setAttribute("aria-pressed", String(plainSelected));
    if (plainSelected) focusId = null;
    syncSwitches();
    keepParagraphStill(rerenderSpeakersAndProse);
  }

  btnVivid.addEventListener("click", () => setPresentationMode(false));
  btnPlain.addEventListener("click", () => setPresentationMode(true));

  // Điều hướng cuối trang .rd-nav
  const bottomNav = document.createElement("nav");
  bottomNav.className = "rd-nav";
  bottomNav.setAttribute("aria-label", "Điều hướng chương");

  if (prevChapter) {
    const prevBtn = document.createElement("button");
    prevBtn.type = "button";
    prevBtn.className = "btn";
    if (typeof _uiCreateIcon === "function") prevBtn.appendChild(_uiCreateIcon("i-left", "ic ic-sm"));
    prevBtn.appendChild(document.createTextNode(`Chương ${prevChapter.number} · ${prevChapter.title || ""}`));
    prevBtn.addEventListener("click", () => navigateTo(`#/chapters/${prevChapter.id}/read`));
    bottomNav.appendChild(prevBtn);
  } else {
    bottomNav.appendChild(document.createElement("span"));
  }

  if (nextChapter) {
    const nextHasText = Boolean(
      nextChapter.has_text ||
        Number(nextChapter.word_count || 0) > 0 ||
        nextChapter.current_chapter_version_id
    );
    if (nextHasText) {
      const nextBtn = document.createElement("button");
      nextBtn.type = "button";
      nextBtn.className = "btn";
      nextBtn.appendChild(document.createTextNode(`Chương ${nextChapter.number} · ${nextChapter.title || ""}`));
      if (typeof _uiCreateIcon === "function") nextBtn.appendChild(_uiCreateIcon("i-chev", "ic ic-sm"));
      nextBtn.addEventListener("click", () => navigateTo(`#/chapters/${nextChapter.id}/read`));
      bottomNav.appendChild(nextBtn);
    } else {
      const lockWrap = document.createElement("span");
      lockWrap.className = "locked rd-next-locked";
      const nextBtn = document.createElement("button");
      nextBtn.type = "button";
      nextBtn.className = "btn";
      nextBtn.setAttribute("aria-disabled", "true");
      nextBtn.setAttribute("aria-describedby", "rd-next-why");
      nextBtn.appendChild(document.createTextNode(`Chương ${nextChapter.number} `));
      if (typeof _uiCreateIcon === "function") nextBtn.appendChild(_uiCreateIcon("i-chev", "ic ic-sm"));
      const why = document.createElement("span");
      why.className = "locked-why";
      why.id = "rd-next-why";
      why.textContent = _rdMsg(
        "rd_next_locked",
        { n: nextChapter.number },
        `Chương ${nextChapter.number} chưa có chữ.`
      ).title;
      lockWrap.appendChild(nextBtn);
      lockWrap.appendChild(why);
      bottomNav.appendChild(lockWrap);
    }
  }

  const mainCol = document.createElement("div");
  mainCol.className = "w-main";
  mainCol.appendChild(article);
  if (parts.length > 0) {
    const chapterEnd = _createChapterEndNode();
    mainCol.appendChild(chapterEnd);
    _watchReaderArrivals([["end", chapterEnd]], seenRows);
  }
  mainCol.appendChild(bottomNav);
  grid.appendChild(chapCol);
  grid.appendChild(mainCol);
  shell.appendChild(pageHeadEl);
  shell.appendChild(stickyTop);
  shell.appendChild(grid);
  container.replaceChildren(styleEl, shell);

  // Hai việc nghe cả trang tự gỡ khi đã sang màn khác
  const onResize = () => {
    if (!shell.isConnected) window.removeEventListener("resize", onResize);
    else if (!_isNarrowWritingScreen() && chapCol.classList.contains("is-open")) {
      chapCol.classList.remove("is-open");
      _uiSyncScrim();
    }
  };
  window.addEventListener("resize", onResize);
  const onEscape = (ev) => {
    if (!shell.isConnected) {
      document.removeEventListener("keydown", onEscape);
      return;
    }
    if (ev.key !== "Escape" || activeRdSetPanel || activePopover) return;
    if (!grid.classList.contains("has-toc") || _isNarrowWritingScreen()) return;
    setTocOpen(false);
    tocBtn.focus();
  };
  document.addEventListener("keydown", onEscape);

  rerenderSpeakersAndProse();

  const placeFromEditor = _takeChapterPlace(chapterId);
  if (placeFromEditor !== null && parts.length > 0) {
    _scrollToPlace(placeFromEditor, getProseRows(), stickyTop);
  }
}

/* ==========================================================================
   Nhận ra từng loại chữ để vẽ cho đúng.
   Máy chủ chỉ chia bảy phần; tin nhắn, thư, biển hiệu, giấy báo, thơ đều là written_text.
   Ở đây xét câu dẫn ngay trước khối chữ. Dấu hiệu trái nhau hoặc không có thì trả null,
   và chữ hiện như thường: thà bỏ sót còn hơn vẽ nhầm.
   ========================================================================== */

/** Chữ thường, bỏ dấu câu, có khoảng trắng hai đầu: tìm " cụm từ " là khớp trọn tiếng, không dính giữa tiếng khác. */
function _lookWords(text) {
  return ` ${String(text || "").normalize("NFC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim()} `;
}

function _lookSentences(text) {
  return String(text || "").split(/(?<=[.!?…])\s+/u).filter(Boolean);
}

/** Cụm từ đứng gần cuối nhất: {key, at}, null khi không có cụm nào. */
function _lookLastCue(words, cues) {
  let best = null;
  for (const [key, list] of Object.entries(cues)) {
    for (const cue of list) {
      const at = words.lastIndexOf(` ${cue} `);
      if (at >= 0 && (!best || at + cue.length > best.at)) best = { key, at: at + cue.length };
    }
  }
  return best;
}

const _WRITTEN_CUES = {
  message: [
    "tin nhắn", "nhắn tin", "dòng tin", "khung chat", "đoạn chat", "ô chat", "nhóm chat", "khung trò chuyện",
    "bàn phím ảo", "bàn phím điện thoại", "nút gửi", "bấm gửi", "ấn gửi", "nhấn gửi", "gửi đi", "người gửi",
    "kết bạn", "zalo", "messenger", "wechat", "điện thoại rung", "màn hình điện thoại",
  ],
  screen: [
    "màn hình", "trang sản phẩm", "trang web", "trang mạng", "ứng dụng", "số dư", "bài đăng", "bình luận", "diễn đàn",
    "dòng trạng thái", "trang cá nhân", "mạng xã hội", "hộp thư", "thư điện tử", "email",
  ],
  note: [
    "mẩu giấy", "mảnh giấy", "giấy nhắn", "bức thư", "lá thư", "phong thư", "trong thư", "viết tay", "nhật ký", "trang vở",
    "trang sổ", "sổ tay", "tấm thiệp", "bưu thiếp", "tấm thiếp",
  ],
  notice: [
    "tờ thông báo", "bản thông báo", "bảng thông báo", "giấy báo", "bảng tin", "danh sách", "quy định", "nội quy",
    "giấy niêm yết", "áp phích", "tờ rơi", "hợp đồng", "hóa đơn", "công văn", "biên bản", "tờ báo", "bài báo", "trang báo",
  ],
  sign: [
    "tấm biển", "biển hiệu", "bảng hiệu", "biển gỗ", "biển tên", "biển báo", "tấm bảng", "bức hoành phi", "hoành phi",
    "bia đá", "bia mộ", "khắc chìm", "khắc nổi", "khắc chữ", "khắc dòng", "đục chạm",
  ],
  verse: [
    "câu thơ", "bài thơ", "đoạn thơ", "vần thơ", "ca dao", "câu hát", "lời hát", "bài hát", "câu đối", "lời khấn",
    "câu hò", "điệu hò", "bài vè", "đồng dao", "ngâm", "hát rằng",
  ],
};

// Ngón tay đang gõ là chữ gửi đi; chữ tự hiện ra là chữ nhận về. "Trả lời", "nhắn lại" thì chưa biết ai làm.
const _MESSAGE_SIDES = {
  sent: ["gõ", "bấm gọn", "bấm gửi", "ấn gửi", "nhấn gửi", "nút gửi", "gửi đi", "soạn"],
  received: [
    "hiện ra", "hiện lên", "hiện ngay", "nhảy ra", "nhảy lên", "bật lên", "người gửi", "bên kia", "gửi đến", "gửi tới",
    "nhận được", "rung lên", "rung liền",
  ],
};
// Hay đi qua trong lời kể mà không phải nơi có chữ: chỉ tin khi nằm ngay ở câu cuối trước khối chữ
const _WRITTEN_WEAK_CUES = new Set(["màn hình", "ứng dụng", "số dư", "email", "danh sách", "quy định", "nội quy", "hợp đồng", "hóa đơn", "ngâm", "sổ tay"]);
const _WRITTEN_STRONG_CUES = Object.fromEntries(
  Object.entries(_WRITTEN_CUES).map(([kind, list]) => [kind, list.filter((cue) => !_WRITTEN_WEAK_CUES.has(cue))])
);
const _MESSAGE_DRAFT_CUES = { draft: ["gõ thử", "nhập dở", "gõ dở", "soạn dở", "định gõ", "đang gõ dở"] };
const _NOTICE_START_RE = /^(thông báo|danh sách|quy định|nội quy|biên bản|hóa đơn|phiếu)(?!\p{L})/iu;

/** Loại của một khối "> ": {kind, side, draft}; kind null là chưa chắc. previousKind: loại của khối "> " ngay trước, nếu còn gần. */
function _lookAtWritten(text, before, after, previousKind) {
  const lines = String(text || "").split("\n").filter((line) => line.trim());
  const closing = _lookSentences(before).slice(-2);
  const lastSentence = _lookWords(closing.at(-1));
  const earlier = _lookWords(closing.length > 1 ? closing[0] : "");
  const isSent = _lookLastCue(lastSentence, { sent: _MESSAGE_SIDES.sent }) !== null;
  const isReceived = _lookLastCue(lastSentence, { received: _MESSAGE_SIDES.received }) !== null;
  let kind = (_lookLastCue(lastSentence, _WRITTEN_CUES) || _lookLastCue(earlier, _WRITTEN_STRONG_CUES))?.key || null;
  // Tin nhắn cũng nằm trên màn hình: có dấu hiệu của tin nhắn thì là tin nhắn
  const isInChat = previousKind === "message" && (isSent || isReceived);
  if (kind === "screen" && (isInChat || _lookLastCue(earlier + lastSentence, { message: _WRITTEN_CUES.message }))) kind = "message";
  if (!kind && (_NOTICE_START_RE.test(lines[0] || "") || lines.filter((line) => /^\d+[.)]\s/.test(line)).length > 1)) kind = "notice";
  if (!kind && isInChat) kind = "message";
  if (!kind) kind = _lookLastCue(_lookWords(_lookSentences(after)[0]), _WRITTEN_STRONG_CUES)?.key || null;

  const longest = Math.max(0, ...lines.map((line) => line.trim().split(/\s+/).length));
  if (kind === "sign" && (lines.length > 3 || longest > 10)) kind = "notice";
  if (kind === "verse" && longest > 14) kind = null;
  if (kind !== "message") return { kind, side: null, draft: false };
  return {
    kind,
    side: isSent === isReceived ? null : isSent ? "sent" : "received",
    draft: isSent && !isReceived && _lookLastCue(_lookWords(closing.join(" ")), _MESSAGE_DRAFT_CUES) !== null,
  };
}

const _VOICE_CUES = {
  // "gầm" đứng một mình thì không tính: "gầm cầu thang", "gầm bàn"
  loud: [
    "quát", "hét", "gào", "thét", "gầm lên", "gầm vang", "gầm thét", "rống lên", "la lớn", "la to", "la toáng", "hô lớn", "hô to",
    "gọi to", "gọi lớn", "gọi với",
  ],
  whisper: [
    "thì thầm", "thầm thì", "thì thào", "lẩm bẩm", "lầm bầm", "lầm rầm", "nói nhỏ", "nói khẽ", "hỏi nhỏ", "nói thầm", "hạ giọng",
    "hạ thấp giọng", "lí nhí", "thều thào",
  ],
  mind: ["truyền âm", "vang lên trong đầu", "vọng lên trong đầu", "vang lên trong thức hải", "vang lên trong tâm trí"],
};
// Trong ống nghe là giọng người ở xa; "chờ đầu dây bên kia nhấc máy" thì người nói lại đang ở gần
const _PHONE_VOICE_RE =
  / (giọng|tiếng) (\p{L}+ ){0,8}((đầu dây|đầu máy|ống nghe|loa điện thoại|loa ngoài) |(trong|từ|qua) điện thoại )| (đầu dây|đầu máy) (bên )?kia (\p{L}+ )?(nói|đáp|hỏi|bảo|cười|giục|reo|thở dài|hét|quát|vang|vọng|ngập ngừng) /u;
const _VOICE_DENIED_RE = / (không|chẳng|chả|chưa|đừng|chớ|khỏi)( \p{L}+)? $/u;
// Không phải người: "Gió gào ngoài hiên"
const _VOICE_NOT_PERSON_RE = / (gió|sóng|bão|mưa|sấm|còi|xe|máy|động cơ|chó|hổ) (\p{L}+ )?(gào|thét|hét|gầm|rống|thì thầm|thì thào) /u;

function _lookVoiceIn(clause) {
  const words = _lookWords(clause);
  if (_PHONE_VOICE_RE.test(words) && !/ (chờ|đợi|trước khi) /u.test(words)) return "phone";
  if (_VOICE_NOT_PERSON_RE.test(words)) return null;
  const kinds = new Set();
  for (const [kind, list] of Object.entries(_VOICE_CUES)) {
    for (const cue of list) {
      const at = words.indexOf(` ${cue} `);
      if (at < 0 || _VOICE_DENIED_RE.test(words.slice(0, at + 1))) continue;
      const rest = words.slice(at + cue.length + 1);
      // "nói nhỏ nhẹ" là dịu dàng, "quát khẽ" là gằn giọng: đều để như nói thường
      if ((cue === "nói nhỏ" && rest.startsWith(" nhẹ ")) || (kind === "loud" && / (khẽ|nhỏ) /u.test(rest.slice(0, 14)))) return null;
      kinds.add(kind);
    }
  }
  return kinds.size === 1 ? [...kinds][0] : null;
}

/** Cách nói của một câu thoại ("loud", "whisper", "phone", "mind") theo lời dẫn sát nó trong cùng đoạn; null là nói thường. */
function _lookAtVoice(before, after) {
  // Lời dẫn đứng sau: chỉ mệnh đề đầu, "… Tiểu Chu thì thầm, giọng hơi rụt rè"
  const next = String(after || "").trim();
  if (next) {
    const voice = _lookVoiceIn(next.split(/[,.;:!?…]/u)[0].split(/\s+/).slice(0, 10).join(" "));
    if (voice) return voice;
  }
  // Lời dẫn đứng trước: phải kết bằng dấu hai chấm, chỉ mệnh đề cuối
  const previous = String(before || "").trim();
  if (!previous.endsWith(":")) return null;
  return _lookVoiceIn(previous.slice(0, -1).split(/[,.;:!?…]/u).at(-1));
}

/** Cách vẽ của từng nhóm đoạn (kết quả _groupPartsByParagraph), theo đúng thứ tự. */
function _lookAtGroups(groups) {
  const textOf = (group) => (group || []).map((part) => part.text || "").join("");
  let lastWritten = { kind: null, at: -99 };
  return groups.map((group, i) => {
    const first = group[0];
    if (group.length === 1 && first.text_part === "written_text") {
      const previousKind = i - lastWritten.at <= 14 ? lastWritten.kind : null;
      const look = _lookAtWritten(first.text, textOf(groups[i - 1]), textOf(groups[i + 1]), previousKind);
      lastWritten = { kind: look.kind, at: i };
      return { type: "written", ...look };
    }
    if (group.length === 1 && first.text_part === "thought") return { type: "thought" };
    const voices = group.map((part, k) => {
      if (part.text_part !== "dialogue") return null;
      const near = (other) => (other && other.text_part === "narration" ? other.text : "");
      return _lookAtVoice(near(group[k - 1]), near(group[k + 1]));
    });
    // Đã nói qua máy thì các câu sau trong đoạn cũng qua máy
    const phoneAt = voices.indexOf("phone");
    const heard = voices.map((voice, k) => (phoneAt >= 0 && k > phoneAt && group[k].text_part === "dialogue" ? "phone" : voice));
    return voices.some(Boolean) ? { type: "voices", voices: heard } : null;
  });
}

/* ---------- Dựng phần tử ---------- */

/** Hình nét nhỏ đi kèm chữ; trình đọc màn hình bỏ qua. shapes: [["path", {d: "…"}], …]. */
function _lookDraw(className, viewBox, shapes) {
  const svgNs = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNs, "svg");
  svg.setAttribute("class", className);
  svg.setAttribute("viewBox", viewBox);
  svg.setAttribute("aria-hidden", "true");
  for (const [tag, attrs] of shapes) {
    const shape = document.createElementNS(svgNs, tag);
    for (const [name, value] of Object.entries(attrs)) shape.setAttribute(name, value);
    svg.appendChild(shape);
  }
  return svg;
}

function _lookSpan(className, text) {
  const span = document.createElement("span");
  span.className = className;
  span.textContent = text;
  return span;
}

/** Khối "> ": tin nhắn thì mỗi dòng một bong bóng; loại khác thì cả khối nằm trên một tờ. */
function _dressReaderWritten(row, text, look) {
  row.classList.add(`look-${look.kind || "slip"}`);
  if (look.side) row.classList.add(`is-${look.side}`);
  if (look.draft) row.classList.add("is-draft");
  const sheet = look.kind === "message" ? row : row.appendChild(_lookSpan("look-sheet", ""));
  const lines = text.split("\n");
  lines.forEach((line, i) => {
    // Xuống dòng vẫn nằm trong chữ để chép ra còn đủ dòng
    if (i > 0) sheet.appendChild(document.createTextNode("\n"));
    if (line.trim()) sheet.appendChild(_lookSpan("look-line", line));
  });
  if (look.kind === "screen" && lines.length === 1 && text.length <= 16) row.classList.add("is-short");
}

/** Giọng qua điện thoại có dấu sóng đứng trước. */
function _lookPhoneMark() {
  return _lookDraw("voice-mark", "0 0 20 20", [
    ["path", { d: "M5 7.5v5M9 4.5v11M13 7v6M17 8.8v2.4" }],
  ]);
}

/** Ngắt cảnh: mặt trời xuống dần qua từng cảnh. progress từ 0 tới 1. */
function _createSceneBreakNode(progress = 0.5) {
  const wrap = document.createElement("div");
  wrap.className = "reader-break";
  wrap.setAttribute("role", "separator");
  wrap.setAttribute("aria-label", "Ngắt cảnh");
  wrap.appendChild(
    _lookDraw("sun-path", "0 0 200 52", [
      ["circle", { class: "sun", cx: "100", cy: String(Math.round(13 + progress * 15)), r: "9.5" }],
      ["path", { class: "water", d: "M8 42c12-5 20 4 32 0s20 4 32 0 18 4 28 0 20 4 32 0 20 4 32 0 16 4 28 0", pathLength: "1" }],
    ])
  );
  return wrap;
}

/** Hết chương: mặt trời chạm bóng của nó trên nước. */
function _createChapterEndNode() {
  const wrap = document.createElement("div");
  wrap.className = "reader-end";
  wrap.appendChild(
    _lookDraw("sun-path", "0 0 200 78", [
      ["path", { class: "sun", d: "M81 41a19 19 0 0 1 38 0z" }],
      ["path", { class: "water", d: "M4 42c14-4 24 3 38 0s24 3 38 0 26 3 40 0 24 3 38 0 24 3 38 0", pathLength: "1" }],
      ["path", { class: "glint", d: "M83 48h34M87 54h26M85 60h12M102 60h11M93 66h14M97 72h6" }],
    ])
  );
  wrap.appendChild(_lookSpan("reader-end-t", "Hết chương"));
  return wrap;
}

/** Con thuyền đi trên vạch dưới thanh công cụ, theo đúng chỗ đang đọc (app.css). */
function _createReadingBoat() {
  const line = document.createElement("div");
  line.className = "rd-voyage";
  line.setAttribute("aria-hidden", "true");
  const course = document.createElement("div");
  course.className = "rd-course";
  course.appendChild(
    _lookDraw("rd-boat", "0 0 40 20", [
      ["path", { d: "M1 13c5 1.6 11 2.2 19 2.2S34 14.6 39 13c-2.6 3.7-6.5 5.5-10.5 5.5h-17C7.5 18.5 3.6 16.7 1 13z" }],
      ["path", { d: "M13 14.5c.3-4 2.6-6 6.5-6s6.2 2 6.5 6z" }],
      ["path", { d: "M27.3 6.9L31 4l3.7 2.9zM29.3 7.7h3.4l.9 6.3h-5.2z" }],
    ])
  );
  line.appendChild(course);
  return line;
}

/** Các hàng có hiệu ứng thì chờ tới lúc hiện ra trên màn hình, mỗi hàng một lần; seenRows nhớ hàng đã chạy. */
function _watchReaderArrivals(rows, seenRows) {
  if (typeof IntersectionObserver !== "function") return;
  const indexOf = new Map();
  const observer = new IntersectionObserver(
    (entries) => {
      const arrived = entries.filter((entry) => entry.isIntersecting && indexOf.has(entry.target));
      arrived.forEach((entry, order) => {
        const row = entry.target;
        observer.unobserve(row);
        seenRows.add(indexOf.get(row));
        // Vài tin nhắn cùng lọt vào màn hình thì tới lần lượt
        setTimeout(() => row.classList.replace("is-waiting", "is-arriving"), Math.min(order, 5) * 160);
      });
    },
    { rootMargin: "0px 0px -8% 0px" }
  );
  for (const [i, row] of rows) {
    if (seenRows.has(i)) continue;
    indexOf.set(row, i);
    row.classList.add("is-waiting");
    observer.observe(row);
  }
}
