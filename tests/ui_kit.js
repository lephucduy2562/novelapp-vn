/* ==========================================================================
   ui_kit.js — Dựng trang kiểm độc lập bằng đúng bộ vẽ thành phần của app.
   Không gọi API thật, không phụ thuộc thư mục mẫu hay giao việc.
   ========================================================================== */

(function () {
  const _KIT_STATE = {
    nextScenario: "open_has_proposals",
    saveState: "saved",
    activeTab: "now",
    inlineDrafts: {},
    inlineValue:
      "Lớn lên ở phố ven sông, theo ông nội học nghề mộc từ năm mười bốn tuổi.\nQuen đo đạc bằng mắt, ít nói khi đông người, chỉ hay kể chuyện cũ mỗi khi trời trở gió.\nTính cẩn trọng nhưng một khi đã hứa việc gì thì giữ trọn tới cùng.",
  };

  function _syncToolbarUrl() {
    const theme = document.documentElement.getAttribute("data-theme") || "light";
    const motion = document.documentElement.getAttribute("data-motion") || "on";
    try {
      const q = new URLSearchParams(window.location.search);
      if (theme === "dark") q.set("theme", "dark");
      else q.delete("theme");
      if (motion === "off") q.set("motion", "off");
      else q.delete("motion");
      const qs = q.toString();
      window.history.replaceState(null, "", qs ? `?${qs}` : window.location.pathname);
    } catch (_e) {
      // Môi trường không cho replaceState
    }
  }

  function _renderToolbar() {
    const bar = document.getElementById("kit-toolbar");
    if (!bar) return;
    bar.replaceChildren();

    const curTheme = document.documentElement.getAttribute("data-theme") || "light";
    const curMotion = document.documentElement.getAttribute("data-motion") || "on";

    const themeWrap = document.createElement("div");
    themeWrap.className = "kit-row";
    const themeLbl = document.createElement("span");
    themeLbl.className = "label-sm";
    themeLbl.textContent = "Phông";
    const segTheme = document.createElement("div");
    segTheme.className = "seg";
    segTheme.setAttribute("role", "group");
    segTheme.setAttribute("aria-label", "Chọn phông giao diện");
    for (const [val, label] of [
      ["light", "Giấy dó"],
      ["dark", "Sơn mài"],
    ]) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = label;
      btn.setAttribute("aria-pressed", curTheme === val ? "true" : "false");
      btn.addEventListener("click", (ev) => {
        setAppTheme(val, { x: ev.clientX, y: ev.clientY });
        _syncToolbarUrl();
        _renderToolbar();
        _renderKitScreen();
      });
      segTheme.appendChild(btn);
    }
    themeWrap.appendChild(themeLbl);
    themeWrap.appendChild(segTheme);

    const motionWrap = document.createElement("div");
    motionWrap.className = "kit-row";
    const motionBtn = _uiRenderSwitch({
      label: "Hiệu ứng chuyển động",
      checked: curMotion === "on",
      onChange: (on) => {
        setAppMotion(on ? "on" : "off");
        _syncToolbarUrl();
      },
    });
    motionWrap.appendChild(motionBtn);

    const scanBtn = document.createElement("button");
    scanBtn.type = "button";
    scanBtn.className = "btn btn-sm";
    scanBtn.textContent = "Quét chữ hiển thị";
    scanBtn.addEventListener("click", () => {
      const root = document.getElementById("kit-screen");
      const scanRes = _uiScanDisplayText(root);
      const auditRes = _uiAuditKitDom(root);
      if (
        scanRes.ok &&
        auditRes.fieldsMissingInfo === 0 &&
        auditRes.infoButtonsMissingKey === 0 &&
        auditRes.lockedButtonsMissingReason === 0 &&
        auditRes.nestedButtons === 0
      ) {
        showToast(
          `Sạch chữ hiển thị · ${auditRes.fieldsTotal} ô đều có hướng dẫn, 0 nút khóa thiếu lý do.`
        );
      } else {
        showToast(
          `Cần xem: ${scanRes.issues.length} chữ lọt, ${auditRes.fieldsMissingInfo} ô thiếu nút hướng dẫn, ${auditRes.lockedButtonsMissingReason} nút khóa thiếu lý do.`,
          { isError: true }
        );
      }
    });

    bar.appendChild(themeWrap);
    bar.appendChild(motionWrap);
    const sp = document.createElement("span");
    sp.className = "spacer";
    bar.appendChild(sp);
    bar.appendChild(scanBtn);
  }

  function _makeSection(title) {
    const sec = document.createElement("section");
    sec.className = "kit-sec";
    const h2 = document.createElement("h2");
    h2.textContent = title;
    const grid = document.createElement("div");
    grid.className = "kit-grid";
    sec.appendChild(h2);
    sec.appendChild(grid);
    return { sec, grid };
  }

  function _makeCard(title, span2 = false) {
    const card = document.createElement("div");
    card.className = `card kit-item${span2 ? " span2" : ""}`;
    if (title) {
      const t = document.createElement("div");
      t.className = "kit-t";
      t.textContent = title;
      card.appendChild(t);
    }
    return card;
  }

  function _renderKitScreen() {
    const screen = document.getElementById("kit-screen");
    if (!screen) return;
    screen.replaceChildren();

    // 1. Khung đầu màn & dòng Việc tiếp theo
    const headSaveMark = _uiRenderSaveMark({
      state: _KIT_STATE.saveState,
      timeText: _KIT_STATE.saveState === "saved" ? "21:40" : "",
      onRetry: () => {
        _KIT_STATE.saveState = "saved";
        _uiUpdateSaveMark(headSaveMark, { state: "saved", timeText: "21:41", play: true });
        showToast("Đã lưu lại thành công.");
      },
    });

    const headMenuBtn = document.createElement("button");
    headMenuBtn.type = "button";
    headMenuBtn.className = "btn btn-icon";
    headMenuBtn.setAttribute("aria-label", "Thêm thao tác của màn");
    headMenuBtn.setAttribute("aria-haspopup", "menu");
    headMenuBtn.setAttribute("aria-expanded", "false");
    headMenuBtn.appendChild(_uiCreateIcon("i-more", "ic"));
    headMenuBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      _uiOpenMenu(headMenuBtn, [
        {
          label: "Xem lịch sử sửa",
          icon: "i-history",
          onSelect: () => showToast("Đã mở lịch sử sửa thử nghiệm."),
        },
        {
          label: "Xóa chương này",
          icon: "i-trash",
          danger: true,
          disabledReason: "Chỉ xóa được chương mới nhất; chương này đã có chương sau.",
        },
        {
          label: "Bỏ vào thùng rác…",
          icon: "i-trash",
          danger: true,
          onSelect: async () => {
            const ok = await _uiConfirm({
              title: "Bỏ nhân vật này vào thùng rác?",
              body: "Nhân vật sẽ rời danh sách chính. Chữ các chương đã viết giữ nguyên; bạn lấy lại được trong Thùng rác bất cứ lúc nào.",
              confirmLabel: "Bỏ vào thùng rác",
              cancelLabel: "Thôi",
              danger: true,
              dangerIcon: "i-trash",
              trigger: headMenuBtn,
            });
            if (ok) {
              showToast("Đã bỏ vào thùng rác.", {
                onUndo: () => showToast("Đã hoàn tác, nhân vật trở lại danh sách."),
              });
            }
          },
        },
      ]);
    });

    const headEl = _uiRenderPageHead({
      crumbs: [
        { label: "Tủ sách", href: "#kit-top" },
        { label: "Ký ức xưởng mộc", href: "#kit-book" },
        { label: "Bộ thành phần dùng chung" },
      ],
      title: "Bộ thành phần dùng chung",
      stageTag: "Hồi 2 · chương 8 trong 12",
      actions: [headMenuBtn],
      saveMarkEl: headSaveMark,
    });
    screen.appendChild(headEl);

    const nextHost = document.createElement("div");
    nextHost.id = "kit-next-host";
    const renderNextArea = () => {
      nextHost.replaceChildren();
      const stateMap = {};
      stateMap[_KIT_STATE.nextScenario] = true;
      const bar = _uiRenderNextBar({
        screenKey: "char_card",
        state: stateMap,
        params: {
          name: "Minh",
          n: 7,
          k: 3,
          act: 3,
          next: 10,
          what: "sửa mục Chuyện cũ",
        },
        onAction: (rule) => {
          showToast(`Đã gọi thao tác: ${rule.button}`);
        },
      });
      nextHost.appendChild(bar);
      if (typeof _uiSyncScreenEditingState === "function") {
        _uiSyncScreenEditingState(nextHost);
      }
    };
    renderNextArea();
    screen.appendChild(nextHost);

    const wrap = document.createElement("div");
    wrap.className = "kit-wrap";
    screen.appendChild(wrap);

    // 2. Điều hướng nhóm, thẻ chọn và chọn trạng thái Việc tiếp theo
    const navSec = _makeSection("Khung chứa và thẻ chọn");
    const nextSwitchCard = _makeCard("Trạng thái dòng Việc tiếp theo");
    const nextCtrlRow = document.createElement("div");
    nextCtrlRow.className = "kit-row";
    const nextCtrlLbl = document.createElement("span");
    nextCtrlLbl.className = "label-sm";
    nextCtrlLbl.textContent = "Tình huống thử";
    const nextSegGroup = document.createElement("div");
    nextSegGroup.className = "seg";
    nextSegGroup.setAttribute("role", "group");
    nextSegGroup.setAttribute("aria-label", "Chọn tình huống thử dòng Việc tiếp theo");
    const nextScenarioOptions = [
      { value: "open_has_proposals", label: "Có việc chính" },
      { value: "editing", label: "Đang sửa" },
      { value: "nothing", label: "Yên lặng" },
    ];
    const nextSegBtns = [];
    for (const opt of nextScenarioOptions) {
      const sBtn = document.createElement("button");
      sBtn.type = "button";
      sBtn.textContent = opt.label;
      sBtn.setAttribute(
        "aria-pressed",
        _KIT_STATE.nextScenario === opt.value ? "true" : "false"
      );
      sBtn.addEventListener("click", () => {
        _KIT_STATE.nextScenario = opt.value;
        for (const b of nextSegBtns) {
          b.setAttribute("aria-pressed", b === sBtn ? "true" : "false");
        }
        renderNextArea();
      });
      nextSegBtns.push(sBtn);
      nextSegGroup.appendChild(sBtn);
    }
    nextCtrlRow.appendChild(nextCtrlLbl);
    nextCtrlRow.appendChild(nextSegGroup);
    nextSwitchCard.appendChild(nextCtrlRow);
    navSec.grid.appendChild(nextSwitchCard);

    const askCard = _makeCard("Menu Nhờ AI và hộp hỏi khi rời chỗ đang sửa");
    const askRow = document.createElement("div");
    askRow.className = "kit-row";
    askRow.appendChild(
      _uiRenderAskAi([
        { label: "Viết lại đoạn", hint: "AI viết một bản khác, bạn xem rồi mới nhận.", onSelect: () => showToast("Viết lại đoạn") },
        { label: "Gợi ý đoạn tiếp", hint: "AI đưa ba hướng cho đoạn sau.", onSelect: () => showToast("Gợi ý đoạn tiếp") },
        { label: "Sửa văn", disabledReason: "Chương chưa có chữ nào.", onSelect: () => {} },
      ])
    );
    const leaveBtn = document.createElement("button");
    leaveBtn.type = "button";
    leaveBtn.className = "btn";
    leaveBtn.textContent = "Rời màn khi đang sửa dở";
    leaveBtn.addEventListener("click", async () => {
      const left = await _uiConfirmLeave({ title: "Rời thẻ nhân vật?", body: "Mục Chuyện cũ đang sửa dở." });
      showToast(left ? "Đã bỏ phần sửa." : "Vẫn ở lại sửa.");
    });
    askRow.appendChild(leaveBtn);
    askCard.appendChild(askRow);
    navSec.grid.appendChild(askCard);

    const tabsCard = _makeCard("Thẻ chọn và bàn phím mũi tên");
    const tabsBar = document.createElement("div");
    tabsBar.className = "tabs";
    tabsBar.setAttribute("role", "tablist");
    tabsBar.setAttribute("aria-label", "Các phần của thẻ");
    const tabPanel = document.createElement("div");
    tabPanel.setAttribute("role", "tabpanel");
    tabPanel.className = "muted";
    const tabDefs = [
      ["now", "Lúc này", "Thông tin hiện tại của nhân vật tính tới chương mới nhất."],
      ["profile", "Hồ sơ", "Năm mảng bền của nhân vật, sửa tại chỗ."],
      ["rel", "Quan hệ", "Các thẻ đôi với những nhân vật có dây dưa trực tiếp."],
    ];
    const renderTabs = () => {
      tabsBar.replaceChildren();
      for (const [id, label, desc] of tabDefs) {
        const tBtn = document.createElement("button");
        tBtn.type = "button";
        tBtn.className = "tab";
        tBtn.setAttribute("role", "tab");
        tBtn.setAttribute("aria-selected", _KIT_STATE.activeTab === id ? "true" : "false");
        tBtn.textContent = label;
        tBtn.addEventListener("click", () => {
          _KIT_STATE.activeTab = id;
          renderTabs();
        });
        tabsBar.appendChild(tBtn);
        if (_KIT_STATE.activeTab === id) {
          tabPanel.textContent = desc;
        }
      }
    };
    renderTabs();
    tabsCard.appendChild(tabsBar);
    tabsCard.appendChild(tabPanel);
    navSec.grid.appendChild(tabsCard);

    wrap.appendChild(navSec.sec);

    // 3. Nút & nút khóa
    const btnSec = _makeSection("Nút bấm và nút khóa kèm lý do");
    const btnCard = _makeCard("Các kiểu nút");
    const row1 = document.createElement("div");
    row1.className = "kit-row";
    const bSec = document.createElement("button");
    bSec.type = "button";
    bSec.className = "btn";
    bSec.textContent = "Phiên bản";
    const bQuiet = document.createElement("button");
    bQuiet.type = "button";
    bQuiet.className = "btn btn-quiet";
    bQuiet.textContent = "Xem thêm";
    const bSm = document.createElement("button");
    bSm.type = "button";
    bSm.className = "btn btn-sm";
    bSm.textContent = "Nút nhỏ";
    row1.appendChild(bSec);
    row1.appendChild(bQuiet);
    row1.appendChild(bSm);

    const row2 = document.createElement("div");
    row2.className = "kit-row";
    const bDanger = document.createElement("button");
    bDanger.type = "button";
    bDanger.className = "btn btn-danger";
    bDanger.appendChild(_uiCreateIcon("i-trash", "ic ic-sm"));
    bDanger.appendChild(document.createTextNode("Bỏ vào thùng rác"));
    bDanger.addEventListener("click", async () => {
      const ok = await _uiConfirm({
        title: "Bỏ mục này vào thùng rác?",
        body: "Bạn có thể lấy lại mục này trong Thùng rác bất cứ lúc nào.",
        confirmLabel: "Bỏ vào thùng rác",
        danger: true,
        dangerIcon: "i-trash",
        trigger: bDanger,
      });
      if (ok) showToast("Đã bỏ vào thùng rác.");
    });

    const bIcon = document.createElement("button");
    bIcon.type = "button";
    bIcon.className = "btn btn-icon";
    bIcon.setAttribute("aria-label", "Mở trình đơn thao tác phụ");
    bIcon.setAttribute("aria-haspopup", "menu");
    bIcon.setAttribute("aria-expanded", "false");
    bIcon.appendChild(_uiCreateIcon("i-more", "ic"));
    bIcon.addEventListener("click", (ev) => {
      ev.stopPropagation();
      _uiOpenMenu(bIcon, [
        { label: "Đổi tên", icon: "i-pen", onSelect: () => showToast("Đã chọn Đổi tên.") },
        { label: "Xóa hẳn", icon: "i-trash", danger: true, disabledReason: "Đưa vào Thùng rác trước khi xóa hẳn." },
      ]);
    });

    const bHasWork = document.createElement("button");
    bHasWork.type = "button";
    bHasWork.className = "btn has-work";
    bHasWork.appendChild(_uiCreateIcon("i-check-doc", "ic ic-sm"));
    bHasWork.appendChild(document.createTextNode("Kiểm tra"));
    bHasWork.appendChild(_uiRenderCountBadge(2, "việc cần xem"));

    row2.appendChild(bDanger);
    row2.appendChild(bIcon);
    row2.appendChild(bHasWork);
    btnCard.appendChild(row1);
    btnCard.appendChild(row2);
    btnSec.grid.appendChild(btnCard);

    const lockCard = _makeCard("Nút khóa có lý do ngay dưới");
    const lockedWrap = document.createElement("div");
    lockedWrap.className = "locked";
    const lockBtn = document.createElement("button");
    lockBtn.type = "button";
    lockBtn.className = "btn";
    lockBtn.appendChild(_uiCreateIcon("i-lock", "ic ic-sm"));
    lockBtn.appendChild(document.createTextNode("Sửa văn chương này"));
    const lockWhy = document.createElement("span");
    lockWhy.className = "locked-why";
    _uiBindLockedButton(
      lockBtn,
      lockWhy,
      "Chương đang có lượt viết chạy. Chờ lượt viết xong rồi sửa văn."
    );
    lockedWrap.appendChild(lockBtn);
    lockedWrap.appendChild(lockWhy);
    lockCard.appendChild(lockedWrap);
    btnSec.grid.appendChild(lockCard);
    wrap.appendChild(btnSec.sec);

    // 4. Ô nhập, nút i, công tắc, chọn nhiều, chọn màu, nhãn, 3 mức
    const formSec = _makeSection("Ô nhập, lựa chọn và nhãn");
    const inputCard = _makeCard("Ô một dòng, tự cao, vượt ngưỡng và báo lỗi");
    const fAlias = _uiRenderField({
      label: "Tên gọi khác",
      infoKey: "f_alias",
      value: "chú Minh, Minh thợ mộc",
    });
    const fLook = _uiRenderField({
      label: "Ngoại hình",
      infoKey: "f_look",
      multiline: true,
      cap: 600,
      value: "Dáng cao gầy, tay nhiều vết chai từ việc bào gỗ. Hay mặc áo vải sẫm màu.",
    });
    const fOver = _uiRenderField({
      label: "Ô vượt mức nên có",
      infoKey: "f_look",
      multiline: true,
      cap: 80,
      value: "Đoạn mô tả này cố tình dài hơn mức tám mươi ký tự để kiểm tra bộ đếm ngưỡng mềm có dấu tam giác và vẫn cho lưu bình thường.",
    });
    const fAge = _uiRenderField({
      label: "Tuổi",
      infoKey: "f_age",
      value: "hai mươi tư",
      error: "Tuổi cần ghi bằng số, ví dụ 24. Để trống nếu chưa muốn ghi.",
    });
    inputCard.appendChild(fAlias.wrap);
    inputCard.appendChild(fLook.wrap);
    inputCard.appendChild(fOver.wrap);
    inputCard.appendChild(fAge.wrap);
    formSec.grid.appendChild(inputCard);

    const pickCard = _makeCard("Chọn liền khối và công tắc");
    pickCard.appendChild(
      _uiRenderSegmented({
        label: "Hạng",
        infoKey: "f_tier",
        value: "main",
        options: [
          { value: "main", label: "Chính" },
          { value: "support", label: "Phụ" },
          { value: "extra", label: "Thoáng qua" },
        ],
      })
    );
    pickCard.appendChild(
      _uiRenderSwitch({
        label: "Màu lời thoại",
        checked: true,
      })
    );
    formSec.grid.appendChild(pickCard);

    const badgeCard = _makeCard("Nhãn và phân biệt chưa có dữ liệu với số 0");
    const tagRow = document.createElement("div");
    tagRow.className = "kit-row";
    for (const [cls, txt] of [
      ["tag", "Phụ"],
      ["tag accent", "Chính"],
      ["tag ok", "Đã nhận"],
      ["tag warn", "Dừng vì lỗi"],
    ]) {
      const sp = document.createElement("span");
      sp.className = cls;
      sp.textContent = txt;
      tagRow.appendChild(sp);
    }
    const zeroRow = document.createElement("div");
    zeroRow.className = "kit-row";
    const zeroSpan = document.createElement("span");
    zeroSpan.className = "tag num";
    zeroSpan.textContent = "Số lỗi tìm thấy: 0";
    const noDataSpan = document.createElement("span");
    noDataSpan.className = "tag";
    noDataSpan.textContent = "Số token: chưa có dữ liệu";
    zeroRow.appendChild(zeroSpan);
    zeroRow.appendChild(noDataSpan);

    badgeCard.appendChild(tagRow);
    badgeCard.appendChild(zeroRow);
    formSec.grid.appendChild(badgeCard);
    wrap.appendChild(formSec.sec);

    // 5. Khối gập, Nâng cao và sửa tại chỗ
    const longSec = _makeSection("Khối gập một dòng và sửa tại chỗ");
    const colCard = _makeCard("Khối gập một dòng và khối Nâng cao");
    const srows = document.createElement("div");
    srows.className = "srows";
    const rBody1 = document.createElement("p");
    rBody1.className = "prose";
    rBody1.textContent = "Mỗi khối dài đều gập thành một dòng gồm tên, loại và tóm tắt; bấm mới mở ra xem trọn.";
    srows.appendChild(
      _uiRenderCollapsible({
        title: "Hồi 2 · Mùa gió chướng",
        kindTag: "Chương 5–8",
        summary: "Xưởng gỗ bị ngập, sổ nợ cũ lộ ra.",
        bodyNode: rBody1,
        open: true,
      })
    );
    const advBody = document.createElement("p");
    advBody.className = "prose";
    advBody.textContent = "Các tùy chọn ít dùng được gập gọn một dòng để giữ màn hình thoáng.";
    srows.appendChild(
      _uiRenderCollapsible({
        title: "Nâng cao",
        kindTag: "3 tùy chọn",
        summary: "Cổng mở chương, luật nuôi và ngưỡng nhắc.",
        bodyNode: advBody,
        open: false,
      })
    );
    _uiKeepOneOpen(srows);
    colCard.appendChild(srows);
    longSec.grid.appendChild(colCard);

    const editCard = _makeCard("Chữ dài ba dòng và sửa tại chỗ");
    const inlineBlock = _uiRenderInlineEditable({
      key: "past_demo",
      label: "Chuyện cũ",
      infoKey: "f_past",
      value: _KIT_STATE.inlineValue,
      cap: 2000,
      draftStore: _KIT_STATE.inlineDrafts,
      onSave: (val) => {
        _KIT_STATE.inlineValue = val;
        _uiUpdateSaveMark(headSaveMark, { state: "saved", play: true });
        showToast("Đã lưu mục Chuyện cũ.");
      },
    });
    editCard.appendChild(inlineBlock);
    longSec.grid.appendChild(editCard);

    wrap.appendChild(longSec.sec);

    // 6. Báo tin, trống, tải, hộp thoại, ngăn kéo và dấu lưu
    const fbSec = _makeSection("Báo tin, trạng thái tải, lớp nổi và dấu lưu");
    const msgCard = _makeCard("Tin nhắc, cảnh báo, lỗi có chi tiết kỹ thuật gập và tin xong");
    msgCard.appendChild(
      _uiRenderMessage({
        kind: "info",
        title: "Hồi 3 chưa có nhân vật trọng tâm.",
        body: "Lập danh sách để AI biết hồi này xoay quanh ai.",
      })
    );
    msgCard.appendChild(
      _uiRenderMessage({
        kind: "warn",
        title: "Chương này không phải chương mới nhất.",
        body: "Sửa chữ ở đây không cập nhật sổ truyện.",
      })
    );
    msgCard.appendChild(
      _uiRenderMessage({
        kind: "err",
        title: "Chưa lưu được chương 8.",
        body: "Máy chủ của app không trả lời. Chữ bạn vừa gõ vẫn còn trong trình duyệt.",
        buttonLabel: "Thử lại",
        onButton: () => showToast("Đang thử lại…"),
        technicalDetail: "PUT /api/chapters/8 · HTTP 500 · Lỗi kết nối cục bộ",
      })
    );
    msgCard.appendChild(
      _uiRenderMessage({
        kind: "ok",
        title: "Đã nhận đề xuất.",
        body: "Thẻ nhân vật đã cập nhật.",
      })
    );
    const toastRow = document.createElement("div");
    toastRow.className = "kit-row";
    const tUndoBtn = document.createElement("button");
    tUndoBtn.type = "button";
    tUndoBtn.className = "btn btn-sm";
    tUndoBtn.textContent = "Thông báo có Hoàn tác";
    tUndoBtn.addEventListener("click", () => {
      showToast("Đã nhận đề xuất.", {
        onUndo: () => showToast("Đã hoàn tác."),
      });
    });
    const tPlainBtn = document.createElement("button");
    tPlainBtn.type = "button";
    tPlainBtn.className = "btn btn-sm";
    tPlainBtn.textContent = "Thông báo thường";
    tPlainBtn.addEventListener("click", () => {
      showToast("Đã sao chép văn bản.");
    });
    toastRow.appendChild(tUndoBtn);
    toastRow.appendChild(tPlainBtn);
    msgCard.appendChild(toastRow);
    fbSec.grid.appendChild(msgCard);

    const loadCard = _makeCard("Trống, khung xương đang tải và tải lỗi giữ nội dung");
    loadCard.appendChild(
      _uiRenderEmpty({
        picture: "boat",
        title: "Sách này chưa có nhân vật",
        body: "Thêm nhân vật đầu tiên để bắt đầu xây dựng hồ sơ.",
        buttonLabel: "Thêm nhân vật",
        onButton: () => showToast("Mở khung thêm nhân vật."),
      })
    );
    loadCard.appendChild(_uiRenderSkeleton(3));
    const oldContent = document.createElement("p");
    oldContent.className = "muted";
    oldContent.textContent = "Nội dung cũ vẫn hiển thị nguyên vẹn bên dưới khi lần tải lại gặp lỗi.";
    loadCard.appendChild(
      _uiRenderLoadError({
        timeText: "21:30",
        onReload: () => showToast("Đang tải lại danh sách…"),
        contentNode: oldContent,
      })
    );
    fbSec.grid.appendChild(loadCard);

    const layerCard = _makeCard("Hộp thoại, ngăn kéo và dấu đã lưu 4 trạng thái");
    const layerRow = document.createElement("div");
    layerRow.className = "kit-row";

    const openDlgBtn = document.createElement("button");
    openDlgBtn.type = "button";
    openDlgBtn.className = "btn btn-sm";
    openDlgBtn.textContent = "Hộp hỏi 520 px";
    openDlgBtn.addEventListener("click", async () => {
      const ok = await _uiConfirm({
        title: "Bỏ bản nháp chưa lưu?",
        body: "Các chữ bạn vừa gõ chưa được lưu sẽ mất. Bản đã lưu trước đó giữ nguyên.",
        confirmLabel: "Bỏ thay đổi",
        cancelLabel: "Thôi",
        danger: true,
        trigger: openDlgBtn,
      });
      showToast(ok ? "Bạn đã chọn bỏ thay đổi." : "Đã giữ nguyên chữ đang sửa.");
    });

    const openWideBtn = document.createElement("button");
    openWideBtn.type = "button";
    openWideBtn.className = "btn btn-sm";
    openWideBtn.textContent = "Hộp rộng 640 px";
    openWideBtn.addEventListener("click", () => {
      const tblWrap = document.createElement("div");
      const p = document.createElement("p");
      p.textContent = "Hộp thoại rộng 640 px dùng khi cần bày bảng đối chiếu nhỏ trước khi lưu.";
      tblWrap.appendChild(p);
      _uiOpenDialog({
        title: "Xem trước những chỗ liên quan",
        bodyNode: tblWrap,
        wide: true,
        showCloseButton: true,
        trigger: openWideBtn,
        actions: [
          { label: "Thôi", autofocus: true, onClick: () => _uiCloseDialog(true, true) },
          { label: "Tiếp tục lưu", primary: true, onClick: () => { _uiCloseDialog(true, false); showToast("Đã lưu."); } },
        ],
      });
    });

    const openDrwBtn = document.createElement("button");
    openDrwBtn.type = "button";
    openDrwBtn.className = "btn btn-sm";
    openDrwBtn.textContent = "Ngăn kéo 580 px";
    openDrwBtn.addEventListener("click", () => {
      const drwBody = document.createElement("p");
      drwBody.className = "prose";
      drwBody.textContent = "Ngăn kéo trượt từ bên phải để xem thông tin dài mà vẫn giữ ngữ cảnh màn phía sau. Nhấn Esc để đóng và trả tiêu điểm về nút mở.";
      _uiOpenDrawer({
        subtitle: "Đề xuất của AI",
        infoKey: "s_prop",
        title: "Xem chi tiết trong ngăn kéo",
        bodyNode: drwBody,
        trigger: openDrwBtn,
      });
    });

    layerRow.appendChild(openDlgBtn);
    layerRow.appendChild(openWideBtn);
    layerRow.appendChild(openDrwBtn);
    layerCard.appendChild(layerRow);

    const saveStatesWrap = document.createElement("div");
    saveStatesWrap.style.display = "grid";
    saveStatesWrap.style.gap = "10px";
    saveStatesWrap.appendChild(_uiRenderSaveMark({ state: "dirty" }));
    saveStatesWrap.appendChild(_uiRenderSaveMark({ state: "saving" }));
    const demoSavedRow = document.createElement("div");
    demoSavedRow.className = "kit-row";
    const demoSavedMark = _uiRenderSaveMark({ state: "saved", timeText: "21:40" });
    const stampBtn = document.createElement("button");
    stampBtn.type = "button";
    stampBtn.className = "btn btn-sm";
    stampBtn.textContent = "Đóng dấu thử";
    stampBtn.addEventListener("click", () => {
      _uiUpdateSaveMark(demoSavedMark, { state: "saved", play: true });
    });
    demoSavedRow.appendChild(demoSavedMark);
    demoSavedRow.appendChild(stampBtn);
    saveStatesWrap.appendChild(demoSavedRow);
    saveStatesWrap.appendChild(
      _uiRenderSaveMark({
        state: "error",
        onRetry: () => {
          _uiUpdateSaveMark(demoSavedMark, { state: "saved", play: true });
          showToast("Đã thử lưu lại.");
        },
      })
    );
    layerCard.appendChild(saveStatesWrap);
    fbSec.grid.appendChild(layerCard);
    wrap.appendChild(fbSec.sec);

    wrap.querySelectorAll(".autogrow").forEach(_uiAutoGrowTextarea);
    _uiFitClamps(wrap);
  }

  window.addEventListener("DOMContentLoaded", () => {
    try {
      const q = new URLSearchParams(window.location.search);
      const qTheme = q.get("theme");
      const qMotion = q.get("motion");
      if (qTheme === "dark" || qTheme === "light") {
        document.documentElement.setAttribute("data-theme", qTheme);
      }
      if (qMotion === "off" || qMotion === "on") {
        document.documentElement.setAttribute("data-motion", qMotion);
      }
    } catch (_e) {
      // Bỏ qua nếu không đọc được query
    }
    _renderToolbar();
    _renderKitScreen();
  });
})();
