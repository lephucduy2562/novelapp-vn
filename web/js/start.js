/* ==========================================================================
   start.js — Màn hình Bắt đầu (#/start): hướng dẫn lần đầu 3 bước
   ========================================================================== */

const _START_SKIP_KEY = "novelapp_start_skipped";

let _startLoadGen = 0;

function _stMsg(key, params) {
  if (typeof _uiGetMessage === "function") {
    return _uiGetMessage(key, params);
  }
  return { title: key, body: "", button: "" };
}

function _stIcon(id, cls = "ic ic-sm") {
  if (typeof _uiCreateIcon === "function") {
    return _uiCreateIcon(id, cls);
  }
  const sp = document.createElement("span");
  sp.className = cls;
  sp.setAttribute("aria-hidden", "true");
  return sp;
}

function _stExtractProviderInfo(provRes) {
  const providers = Array.isArray(provRes && provRes.providers) ? provRes.providers : [];
  const models = Array.isArray(provRes && provRes.models) ? provRes.models : [];
  const hasAnyProvider = providers.length > 0;
  const hasAnyKey = Boolean(
    (provRes && provRes.configured && provRes.api_key_hint) ||
      providers.some((p) => p && String(p.api_key_hint || "").trim().length > 0)
  );
  const defaultModelName =
    (provRes && (provRes.chat_model || provRes.default_model)) ||
    (models[0] && models[0].name) ||
    "";
  const defaultModelObj = models.find((m) => m && m.name === defaultModelName) || null;
  const defaultProvObj =
    (defaultModelObj &&
      providers.find((p) => p && p.name === defaultModelObj.provider)) ||
    null;
  const firstWithKey =
    (defaultProvObj && String(defaultProvObj.api_key_hint || "").trim().length > 0
      ? defaultProvObj
      : null) ||
    providers.find((p) => p && String(p.api_key_hint || "").trim().length > 0) ||
    defaultProvObj ||
    providers[0] ||
    null;
  return {
    hasAnyProvider,
    hasAnyKey,
    providerName:
      (firstWithKey && firstWithKey.name) ||
      (provRes && provRes.name) ||
      "AI",
    modelName: String(defaultModelName || ""),
  };
}

function _stMarkSkipped() {
  try {
    sessionStorage.setItem(_START_SKIP_KEY, "1");
  } catch (_e) {
    // Trình duyệt chặn sessionStorage
  }
}

/* Ba bước là ba hoa đăng trên mặt nước, thuyền đậu ở bước đang làm (LandscapeFull).
   Chỗ đứng đo theo ba cột chữ; cửa sổ quá hẹp thì ba cột xếp dọc và không có hoa đăng. */
function _stPlaceLandscape(s, f, element, mountain, nowIndex, doneFlags) {
  const horizon = Math.max(0.5, Math.min(0.62, 356 / f.height));
  const narrow = f.aspect < 1.15;
  const tight = window.innerWidth < 1180;
  element.style.setProperty("--water-y", `${Math.round((1 - horizon) * f.height)}px`);
  const steps = [...element.querySelectorAll(".steps3 > li")].map((li) => li.getBoundingClientRect());
  const isRow = steps[0].top === steps[2].top;
  const scale = narrow ? 0.82 : 1;
  s.setBooks([mountain]);
  s.camera = {
    x: 0,
    zoom: Math.min(1.15, (1 - horizon - 0.1) / (f.mountainHeight * 0.52)),
    horizon,
    anchorX: narrow ? 0.7 : 0.66,
    mountainHeight: f.mountainHeight,
    gap: f.gap,
  };
  const radius = tight ? 0.046 : 0.056;
  Object.assign(s, {
    discRadius: radius,
    discX: (tight || !isRow ? steps[2].left + 6 : (steps[0].right + steps[1].left) / 2) / window.innerWidth,
    discY: tight ? 1 - horizon - radius - 0.02 : Math.max(radius + 0.02, (1 - horizon) * 0.5),
    mist: 1.1,
    lotus: 0,
    storkHeight: tight ? 1.2 : 0.3,
    hideBookLanterns: true,
  });
  if (!isRow) return;
  s.extraLanterns = steps.map((box, i) => ({
    x: box.left / f.height + 0.045 * scale,
    y: 0.052,
    h: 0.088 * scale,
    alpha: doneFlags[i] ? 0 : 1,
  }));
  s.activeBoat = { x: steps[nowIndex].left / f.height + 0.185 * scale, y: 0.06, h: 0.092 * scale, alpha: 1 };
}

/* làm xong một bước thì hoa đăng của bước ấy trôi đi, thuyền sang bước sau */
function _stPlayStepDone(boatBefore, lanternsBefore, doneIndex) {
  const V = window.LandscapeView;
  const s = V.state();
  const boat = s.activeBoat;
  const lanterns = s.extraLanterns;
  if (!boat || !boatBefore || !lanternsBefore[doneIndex]) return;
  const leaving = lanternsBefore[doneIndex];
  V.playTransition("start_step", 1.6, (u) => {
    s.activeBoat = u < 1 ? { ...boat, x: V.mix(boatBefore.x, boat.x, V.easeInOut(u)) } : boat;
    s.extraLanterns =
      u < 1
        ? lanterns.map((d, i) =>
            i === doneIndex
              ? { ...leaving, x: leaving.x - 0.05 * u, y: leaving.y - 0.02 * u, alpha: 1 - V.clamp01(u, 0.2, 1) }
              : d
          )
        : lanterns;
  });
}

async function renderStartScreen(container) {
  _startLoadGen += 1;
  const gen = _startLoadGen;
  const routeToken =
    typeof _uiGetRouteToken === "function" ? _uiGetRouteToken() : 0;
  const isStale = () =>
    gen !== _startLoadGen ||
    !container.isConnected ||
    (typeof _uiGetRouteToken === "function" && _uiGetRouteToken() !== routeToken);

  window.LandscapeFull?.prepare();
  if (typeof updateTopbar === "function") {
    updateTopbar({
      visible: true,
      title: "Bắt đầu",
      backHash: null,
    });
  }

  container.replaceChildren(
    typeof _uiCreateSkeletonBlock === "function"
      ? _uiCreateSkeletonBlock("list")
      : document.createTextNode("")
  );

  let provData = null;
  let shelfData = null;
  // Ghi nhớ kết quả lần thử ngay trên màn này (chỉ trong phiên đang mở màn)
  let sessionAiCheck = null; // { tested: bool, ok: bool, providerName, model, checkedAt }

  const reloadData = async () => {
    const [provRes, shelfRes] = await Promise.allSettled([
      callApi("/api/providers", { silentError: true }),
      callApi("/api/shelf", { silentError: true }),
    ]);
    if (isStale()) return { ok: false, stale: true, error: null };
    if (provRes.status === "fulfilled") provData = provRes.value;
    if (shelfRes.status === "fulfilled") shelfData = shelfRes.value;
    const err =
      provRes.status === "rejected"
        ? provRes.reason
        : shelfRes.status === "rejected"
        ? shelfRes.reason
        : null;
    return { ok: !err, stale: false, error: err };
  };

  const firstLoad = await reloadData();
  if (isStale() || firstLoad.stale) return;

  const buildHead = (actions = []) =>
    _uiRenderPageHead({
      crumbs: [
        { label: "Tủ sách", href: "#/shelf", onClick: () => navigateTo("#/shelf") },
        "Bắt đầu",
      ],
      title: "Bắt đầu",
      infoKey: "st_page",
      actions,
    });

  if (!firstLoad.ok) {
    container.replaceChildren(buildHead());
    window.LandscapeFull?.cancel();
    const errMsg = _stMsg("er_load_failed", { what: "trang bắt đầu" });
    const loadErr = firstLoad.error;
    if (typeof _uiRenderMessage === "function") {
      const pad = document.createElement("div");
      pad.className = "pad narrow";
      pad.appendChild(
        _uiRenderMessage({
          kind: "err",
          title: errMsg.title,
          body: errMsg.body || (loadErr && loadErr.detail) || "",
          buttonLabel: "Tải lại",
          onButton: () => renderStartScreen(container),
          technicalDetail: (loadErr && (loadErr.technical || loadErr.detail)) || "",
        })
      );
      container.appendChild(pad);
    }
    return;
  }

  let shownStep = null;

  const render = () => {
    if (isStale()) return;

    const pInfo = _stExtractProviderInfo(provData);
    const books = Array.isArray(shelfData && shelfData.books) ? shelfData.books : [];
    const hasBook = books.length > 0;
    const topBook = hasBook ? books[0] : null;
    // Chưa có cuốn nào đang viết mà có cuốn đang thiết lập dở thì dẫn về đúng cuốn ấy (Q260).
    const setupBook = hasBook ? null : ((shelfData && shelfData.setup_books) || [])[0] || null;
    const setupParams = setupBook && {
      title: setupBook.title,
      part: _BOOK_SETUP_PARTS[_bsPartIndex(setupBook.current_step)].label,
    };
    const openSetup = () => navigateTo(`#/book_setup/${setupBook.id}`);
    const aiSaved = pInfo.hasAnyKey || Boolean(sessionAiCheck && sessionAiCheck.saved);
    const aiFailedThisVisit = Boolean(
      sessionAiCheck && sessionAiCheck.tested && !sessionAiCheck.ok
    );
    const aiPassedThisVisit = Boolean(
      sessionAiCheck && sessionAiCheck.tested && sessionAiCheck.ok
    );
    const displayName = (sessionAiCheck && sessionAiCheck.providerName) || pInfo.providerName;
    const displayModel = (sessionAiCheck && sessionAiCheck.model) || pInfo.modelName;

    const openConnect = (trigger) => {
      if (pInfo.hasAnyProvider && !pInfo.hasAnyKey) {
        navigateTo("#/settings");
        return;
      }
      if (typeof openQuickAiDialog === "function") {
        openQuickAiDialog({
          trigger,
          onSaved: async (result) => {
            if (isStale()) return;
            if (result && result.saved) {
              sessionAiCheck = result;
            }
            await reloadData();
            if (!isStale()) render();
          },
        });
      } else {
        navigateTo("#/settings");
      }
    };

    const autoMsg = _stMsg("st_auto");
    const skipBtn = document.createElement("button");
    skipBtn.type = "button";
    skipBtn.className = "btn";
    skipBtn.textContent = autoMsg.button || "Bỏ qua, vào tủ sách";
    skipBtn.addEventListener("click", () => {
      _stMarkSkipped();
      navigateTo("#/shelf");
    });

    const wrap = document.createElement("div");
    wrap.className = "start";
    wrap.appendChild(buildHead([skipBtn]));
    const note = document.createElement("p");
    note.className = "st-note";
    note.dataset.onLandscape = "sky";
    note.textContent = autoMsg.title;
    wrap.appendChild(note);

    // Bước nên làm trước; nút của bước ấy là nút chính duy nhất của màn
    const nowIndex = hasBook ? 2 : setupBook || (aiSaved && !aiFailedThisVisit) ? 1 : 0;

    const ol = document.createElement("ol");
    ol.className = "steps3";
    ol.dataset.onLandscape = "water";

    // buttons: [nhãn, việc làm khi bấm]; nút đầu của bước đang làm là nút chính
    const addStep = ({ done, title, text, buttons = [], asLink = false }) => {
      const isNow = ol.children.length === nowIndex;
      const li = document.createElement("li");
      li.className = done ? "done" : isNow ? "now" : "";
      if (isNow) li.setAttribute("aria-current", "step");

      const h2 = document.createElement("h2");
      h2.textContent = title;
      const p = document.createElement("p");
      if (done) {
        p.appendChild(_stIcon("i-check", "ic ic-sm"));
        const sr = document.createElement("span");
        sr.className = "sr";
        sr.textContent = "Đã xong. ";
        p.appendChild(sr);
      }
      p.appendChild(document.createTextNode(text));
      li.appendChild(h2);
      li.appendChild(p);

      if (buttons.length > 0) {
        const acts = document.createElement("div");
        acts.className = "st-acts";
        buttons.forEach(([label, onClick], i) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = asLink ? "link" : isNow && i === 0 ? "btn btn-primary" : "btn";
          btn.textContent = label;
          btn.addEventListener("click", () => onClick(btn));
          acts.appendChild(btn);
        });
        li.appendChild(acts);
      }
      ol.appendChild(li);
    };

    // Bước 1: Kết nối AI (4 tình huống bảng 5.4.3)
    if (!aiSaved) {
      const m = _stMsg("st_ai_todo");
      addStep({
        title: "Kết nối AI",
        text: m.title,
        buttons: [[pInfo.hasAnyProvider ? "Mở Cài đặt" : m.button || "Kết nối", openConnect]],
      });
    } else if (aiFailedThisVisit) {
      const m = _stMsg("st_ai_failed", { name: displayName });
      addStep({
        title: "Kết nối AI",
        text: m.title,
        buttons: [[m.button || "Mở Cài đặt", () => navigateTo("#/settings")]],
      });
    } else {
      const m = aiPassedThisVisit
        ? _stMsg("st_ai_done", {
            name: displayName,
            model: displayModel,
            time:
              typeof formatTimeVi === "function"
                ? formatTimeVi(sessionAiCheck.checkedAt || new Date())
                : "",
          })
        : _stMsg("st_ai_saved", { name: displayName, model: displayModel });
      addStep({
        done: true,
        title: "Kết nối AI",
        text: m.title,
        buttons: [[m.button || "Xem ở Cài đặt", () => navigateTo("#/settings")]],
        asLink: true,
      });
    }

    // Bước 2: Tạo cuốn sách đầu tiên
    const createWithAi = (btn) => (aiSaved ? navigateTo("#/book_setup") : openConnect(btn));
    const createByHand = () => navigateTo("#/books/new");
    if (hasBook) {
      addStep({
        done: true,
        title: "Tạo cuốn sách đầu tiên",
        text: _stMsg("st_book_done", { title: topBook.title || "" }).title,
      });
    } else if (setupBook) {
      const m = _stMsg("st_book_setup", setupParams);
      const openWays = (btn) =>
        _uiOpenMenu(btn, [
          { label: _stMsg("sh_way_ai").title, onClick: () => createWithAi(btn) },
          { label: _stMsg("sh_way_manual").title, onClick: createByHand },
        ]);
      addStep({
        title: "Tạo cuốn sách đầu tiên",
        text: m.title,
        buttons: [
          [m.button, openSetup],
          [_stMsg("st_more_book").title, openWays],
        ],
      });
      const moreBtn = ol.children[ol.children.length - 1].querySelectorAll("button")[1];
      moreBtn.setAttribute("aria-haspopup", "menu");
      moreBtn.setAttribute("aria-expanded", "false");
    } else {
      addStep({
        title: "Tạo cuốn sách đầu tiên",
        text: _stMsg("st_book_todo").title,
        buttons: [
          [_stMsg("sh_way_ai").title, createWithAi],
          [_stMsg("sh_way_manual").title, createByHand],
        ],
      });
    }

    // Bước 3: Chuẩn bị chương 1; có sách rồi thì dẫn tới trang Sẵn sàng của sách ấy
    const ready = hasBook ? _uiSelectNext("start", new Set(["has_book"]), { title: String(topBook.title || "") }) : null;
    addStep({
      title: "Chuẩn bị chương 1",
      text: ready ? ready.text : _stMsg("st_prep").title,
      buttons: ready
        ? [[ready.button, () => {
            if (typeof setCurrentBookId === "function") setCurrentBookId(topBook.id);
            navigateTo("#/presets/ready");
          }]]
        : [],
    });

    wrap.appendChild(ol);
    container.replaceChildren(wrap);

    const M = window.LandscapeMountain;
    const S = window.LandscapeFull;
    if (!S) return;
    const mountain = hasBook
      ? M.mountainOf({
          id: topBook.id,
          written: topBook.written_chapter_count,
          planned: topBook.planned_total_chapters,
          act: topBook.current_act_number,
        })
      : setupBook
      ? M.mountainOf({ id: setupBook.id, setupDone: _bsPartIndex(setupBook.current_step) })
      : M.nextBookMountain();
    const before = shownStep === null ? null : window.LandscapeView.state();
    const boatBefore = before && before.activeBoat;
    const lanternsBefore = before && before.extraLanterns;
    S.open(wrap, {
      name: "start",
      restAfter: 6,
      place: (s, f, element) => _stPlaceLandscape(s, f, element, mountain, nowIndex, [aiSaved && !aiFailedThisVisit, hasBook, false]),
    });
    if (shownStep !== null && nowIndex > shownStep) {
      _stPlayStepDone(boatBefore, lanternsBefore, shownStep);
    }
    shownStep = nowIndex;
  };

  render();
}
