/* ==========================================================================
   landscape_view.js — Tranh "Non nước": máy quay, vòng vẽ và hàm chạy cảnh
   Các màn chỉ làm việc với LandscapeView, không gọi thẳng hai lớp vẽ:
     show({restAfter, onDraw, wakesOn})  hiện tranh; restAfter là số giây để yên thì ngừng vẽ,
                                wakesOn(event) cho biết chỗ con trỏ có làm nước chảy lại không
     turnTheme(theme, onHalf)   ngày và đêm quay nửa vòng quanh mép nước để đổi chỗ cho nhau; onHalf đổi nền của cả trang lúc quay được nửa đường
     hide()                     cất tranh; không vẽ và không tốn máy
     state()                    trạng thái tranh (camera, books, mist…), sửa xong thì gọi requestDraw()
     layer()                    lớp đang thật sự vẽ, dùng để hỏi chỗ đứng của núi
     playTransition(…)          cách duy nhất để chạy một cảnh động
   ========================================================================== */
(function() {
  "use strict";

  const clamp01 = (t, a = 0, b = 1) => Math.max(0, Math.min(1, (t - a) / (b - a)));
  const mix = (a, b, t) => a + (b - a) * t;
  const easeInOut = t => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

  const DEFAULT_REST_SECONDS = 4;
  const THEME_TURN_SECONDS = 1.6;
  /* cảnh vừa bắt đầu thì chưa cho bỏ qua, để bấm đúp không làm mất cảnh */
  const SKIP_GUARD_SECONDS = .12;

  const root = document.documentElement;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  let canvas = null;
  /* painter giữ trạng thái chung; still chỉ có khi máy không vẽ được tranh thật */
  let painter = null;
  let still = null;
  let broken = false;
  let shown = false;
  let restSeconds = DEFAULT_REST_SECONDS;
  let onDraw = null;
  let wakesOn = null;
  let turningTo = null;

  const transitions = [];
  let frameId = 0;
  let lastFrame = 0;
  let mustDraw = false;
  let lastActive = 0;
  let slowness = 0;
  let drawCount = 0;
  let swallowClick = false;

  /* ---------- lớp vẽ ---------- */

  const usesStill = () => Boolean(broken || !painter || painter.isStill || painter.lost);

  function makeStill(source) {
    const el = document.createElement("canvas");
    el.id = "landscape-still";
    el.setAttribute("aria-hidden", "true");
    el.hidden = !shown;
    canvas.before(el);
    const layer = new window.LandscapeStill(el, source);
    layer.onTileReady = requestDraw;
    return layer;
  }

  /* đổi qua lại giữa tranh thật và tranh tĩnh; cảnh đang chạy thì tới thẳng đích */
  function syncLayer() {
    const standIn = usesStill();
    if (standIn && !still) {
      still = makeStill(painter);
    }
    canvas.classList.toggle("is-replaced", standIn);
    if (still) {
      still.canvas.hidden = !shown || !standIn;
    }
    if (standIn) {
      finishTransitions();
    }
    requestDraw();
  }

  function failToStill(error) {
    console.warn("Không vẽ được tranh bằng card đồ họa, chuyển sang tranh tĩnh.", error);
    broken = true;
    syncLayer();
  }

  function start() {
    canvas = document.getElementById("landscape");
    try {
      painter = new window.LandscapePainter(canvas);
      painter.onLostChange = syncLayer;
      painter.onFailure = failToStill;
    } catch (error) {
      console.warn("Máy không vẽ được tranh bằng card đồ họa, dùng tranh tĩnh.", error);
      canvas.classList.add("is-replaced");
      still = makeStill(null);
      painter = still;
    }
    setNightNow();
    new MutationObserver(onRootChange).observe(root, { attributeFilter: [ "data-theme", "data-motion" ] });
    reducedMotion.addEventListener("change", onMotionChange);
    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("resize", requestDraw);
    window.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("pointerdown", onSkip, true);
    window.addEventListener("keydown", onSkip, true);
    window.addEventListener("click", onClick, true);
  }

  /* ---------- hiện, cất ---------- */

  function show(options = {}) {
    if (!painter) {
      start();
    }
    shown = true;
    restSeconds = options.restAfter ?? DEFAULT_REST_SECONDS;
    onDraw = options.onDraw || null;
    wakesOn = options.wakesOn || null;
    canvas.hidden = false;
    syncLayer();
    if (!isPlaying("theme")) {
      setNightNow();
    }
    wake();
    return painter;
  }

  function hide() {
    if (!shown) {
      return;
    }
    /* cất trước rồi mới kết thúc cảnh, để cảnh gọi tiếp từ done cũng tới thẳng đích */
    shown = false;
    finishTransitions();
    if (shown) {
      return;
    }
    onDraw = null;
    canvas.hidden = true;
    if (still) {
      still.canvas.hidden = true;
    }
    stopLoop();
  }

  /* ---------- vòng vẽ: 60 khung/giây khi có cảnh, 30 khi để yên, rồi nghỉ hẳn ---------- */

  const isMoving = () => shown && !usesStill() && root.dataset.motion !== "off" && !reducedMotion.matches;
  /* nghỉ hẳn khi nước đã lặng, hoặc khi tờ giấy đã che hết tranh */
  const isResting = () => isMoving() && !transitions.length && (painter.flow === 0 || painter.coveredPart >= 1);

  function requestDraw() {
    mustDraw = true;
    startLoop();
  }

  /* nước chảy lại, tính lại giờ nghỉ */
  function wake() {
    lastActive = performance.now();
    if (painter && painter.flow === 0) {
      painter.flow = .02;
    }
    requestDraw();
  }

  function startLoop() {
    if (shown && !frameId && !document.hidden) {
      frameId = requestAnimationFrame(onFrame);
    }
  }

  function stopLoop() {
    cancelAnimationFrame(frameId);
    frameId = 0;
    lastFrame = 0;
  }

  function onFrame(now) {
    frameId = 0;
    const dt = lastFrame ? (now - lastFrame) / 1000 : .016;
    const busy = transitions.length > 0 || painter.hasPendingTiles || now - lastActive < 900;
    const idleGap = document.hasFocus() ? .030 : .080;
    /* không vượt quá khoảng 60 khung/giây; màn hình 144 Hz thì ba nhịp vẽ một lần, được 48 */
    if (dt > .012 && (mustDraw || isMoving() && dt > (busy ? .0145 : idleGap))) {
      mustDraw = false;
      lastFrame = now;
      if (busy) {
        lowerQualityWhenSlow(dt);
      }
      advance(Math.min(dt, .05));
    }
    if (mustDraw || transitions.length || isMoving() && !isResting()) {
      startLoop();
    } else {
      lastFrame = 0;
    }
  }

  /* máy yếu thì giảm độ nét của tranh, chữ không đổi; một lần khựng lẻ loi thì không tính là yếu */
  function lowerQualityWhenSlow(dt) {
    slowness = slowness * .92 + Math.min(dt, .05) * .08;
    if (slowness > .030 && painter.quality > .4) {
      painter.quality *= .8;
      slowness = .016;
    }
  }

  function advance(dt) {
    for (const item of [ ...transitions ]) {
      /* cảnh trước trong vòng này có thể vừa kết thúc cảnh này */
      if (item.ended) {
        continue;
      }
      item.time += dt;
      if (item.time >= item.seconds) {
        finishTransition(item);
      } else {
        runStep(item, item.time / item.seconds);
      }
    }
    if (!shown) {
      return;
    }
    const moving = isMoving();
    if (moving && !transitions.length) {
      /* còn gợn sóng thì chờ tan hết rồi mới nghỉ */
      const active = performance.now() - lastActive < restSeconds * 1000 || painter.ripples.length > 0;
      const target = active ? painter.waterSpeed : 0;
      painter.flow = mix(painter.flow, target, 1 - Math.exp(-dt * 2.2));
      if (!target && painter.flow < .015) {
        painter.flow = 0;
      }
    } else {
      painter.flow = painter.waterSpeed;
    }
    if (!moving) {
      /* tranh đứng yên thì gợn sóng không tan được, bỏ luôn */
      painter.ripples = [];
      painter.startle = null;
    }
    drawOnce(moving ? dt : 0);
  }

  function drawOnce(dt) {
    drawCount++;
    if (!usesStill()) {
      try {
        painter.draw(dt);
      } catch (error) {
        failToStill(error);
      }
    }
    if (usesStill()) {
      still.draw(0);
    }
    if (painter.hasPendingTiles && !usesStill()) {
      mustDraw = true;
    }
    onDraw?.(layer());
  }

  /* ---------- hàm chạy cảnh ---------- */

  /* Chạy một cảnh dài `seconds` giây. `step(u)` nhận u từ 0 tới 1 và phải đặt được đúng trạng
     thái cuối khi được gọi thẳng với 1, vì tắt hiệu ứng, bỏ qua, cất tranh hay mất card đồ họa
     đều nhảy tới đó. `done()` chạy đúng một lần khi cảnh kết thúc. Chạy lại cùng tên thì cảnh
     cũ bị thay, `done` của cảnh cũ không chạy. Cảnh lặp (`done` gọi lại chính nó) phải hỏi
     isMoving() trước, nếu không sẽ lặp mãi khi tắt hiệu ứng hoặc cất tranh.
     `options.blocking`: cảnh che cả màn; lần bấm để bỏ qua không được rơi xuống nút bên dưới. */
  function playTransition(name, seconds, step, done, options = {}) {
    dropTransition(name);
    const item = { name, seconds, step, done, blocking: Boolean(options.blocking), time: 0 };
    if (!isMoving()) {
      finishTransition(item);
      return;
    }
    transitions.push(item);
    runStep(item, 0);
    requestDraw();
  }

  function runStep(item, u) {
    try {
      item.step(u);
    } catch (error) {
      console.error(`Cảnh "${item.name}" bị lỗi, kết thúc sớm.`, error);
      if (u < 1) {
        finishTransition(item);
      }
    }
  }

  function removeItem(item) {
    const i = transitions.indexOf(item);
    if (i >= 0) {
      transitions.splice(i, 1);
    }
  }

  function finishTransition(item) {
    if (item.ended) {
      return;
    }
    item.ended = true;
    removeItem(item);
    runStep(item, 1);
    try {
      item.done?.();
    } catch (error) {
      console.error(`Phần kết của cảnh "${item.name}" bị lỗi.`, error);
    }
    lastActive = performance.now();
    requestDraw();
  }

  function finishTransitions() {
    [ ...transitions ].forEach(finishTransition);
  }

  /* bỏ một cảnh mà không tới đích, ví dụ khi tác giả bắt đầu tự kéo tranh */
  function dropTransition(name) {
    transitions.filter(item => item.name === name).forEach(item => {
      item.ended = true;
      removeItem(item);
    });
  }

  const isPlaying = name => (name ? transitions.some(item => item.name === name) : transitions.length > 0);

  /* đang có cảnh che cả màn */
  const isCovering = () => transitions.some(item => item.blocking);

  /* bấm chuột hay gõ phím bất kỳ thì tới thẳng đích */
  function onSkip(event) {
    swallowClick = false;
    if (!transitions.length) {
      return;
    }
    if (event.type === "keydown" && [ "Shift", "Control", "Alt", "Meta" ].includes(event.key)) {
      return;
    }
    const blocking = isCovering();
    if (blocking) {
      event.preventDefault();
      event.stopPropagation();
      swallowClick = event.type === "pointerdown";
    }
    if (event.repeat || transitions.every(item => item.time < SKIP_GUARD_SECONDS)) {
      return;
    }
    finishTransitions();
  }

  /* cú bấm vừa dùng để bỏ qua cảnh thì không được bấm luôn nút nằm bên dưới */
  function onClick(event) {
    if (swallowClick) {
      swallowClick = false;
      event.preventDefault();
      event.stopPropagation();
    }
  }

  /* ---------- công tắc Hiệu ứng, nền, cửa sổ, con trỏ ---------- */

  const isNight = () => root.dataset.theme === "dark";

  function setNightNow() {
    dropTransition("theme");
    turningTo = null;
    painter.axisAngle = painter.darkness = isNight() ? 1 : 0;
  }

  /* đổi nền: đường ngày đêm quay nửa vòng quanh mép nước. axisAngle tăng 1 là đi hết một lần, số lẻ là đêm */
  function turnTheme(theme, onHalf) {
    const target = theme === "dark" ? 1 : 0;
    if (!shown) {
      onHalf?.();
      return;
    }
    if (turningTo === theme || !turningTo && painter.axisAngle === target && painter.darkness === target) {
      return;
    }
    turningTo = theme;
    let changed = false;
    const angle0 = painter.axisAngle;
    const dark0 = painter.darkness;
    let angle1 = Math.floor(angle0 + .001) + 1;
    if (angle1 % 2 !== target) {
      angle1++;
    }
    /* chữ đứng trên tranh đổi màu khi đường ngày đêm quét qua, chữ trên giấy đổi cùng cả trang */
    const labels = [ ...document.querySelectorAll("[data-on-landscape]") ].map(el => {
      const box = el.getBoundingClientRect();
      return { el, x: (box.left + Math.min(box.width, 480) / 2) / window.innerHeight, y: 1 - (box.top + box.height / 2) / window.innerHeight };
    });
    playTransition("theme", THEME_TURN_SECONDS, u => {
      painter.axisAngle = mix(angle0, angle1, easeInOut(u));
      painter.darkness = mix(dark0, target, easeInOut(u));
      if (u < 1) {
        /* đường ngày đêm quét tới đâu thì chữ ở đó đổi tới đấy */
        labels.forEach(({ el, x, y }) => el.dataset.theme = painter.themeAt(x, y));
      }
      if (!changed && u > .46) {
        changed = true;
        onHalf?.();
      }
    }, () => {
      painter.axisAngle = target;
      turningTo = null;
      labels.forEach(({ el }) => delete el.dataset.theme);
    });
  }

  function onRootChange(records) {
    if (records.some(r => r.attributeName === "data-motion")) {
      onMotionChange();
    }
    if (records.some(r => r.attributeName === "data-theme")) {
      turnTheme(root.dataset.theme);
    }
  }

  function onMotionChange() {
    if (!isMoving()) {
      finishTransitions();
    }
    wake();
  }

  function onVisibilityChange() {
    if (document.hidden) {
      stopLoop();
    } else {
      requestDraw();
    }
  }

  /* rê chuột lên tranh thì nước chảy lại, trừ khi con trỏ đang ở trong chữ */
  function onPointerMove(event) {
    if (!shown || !isMoving() || event.target.closest?.("input, textarea, [contenteditable], [data-landscape-quiet]") || wakesOn && !wakesOn(event)) {
      return;
    }
    painter.pointer = [ event.clientX / window.innerWidth, 1 - event.clientY / window.innerHeight ];
    wake();
  }

  /* ---------- máy quay ---------- */

  /* khung nhìn theo cỡ cửa sổ; railWidth là bề rộng thanh bên (px). Đơn vị: bề cao khung hình là 1 */
  function frameSize(railWidth = 0) {
    const height = window.innerHeight;
    const aspect = window.innerWidth / height;
    const horizon = Math.min(.52, Math.max(.385, 285 / height));
    return {
      aspect,
      height,
      horizon,
      rail: railWidth / height,
      gap: Math.max(.52, Math.min(.72, aspect * .305)),
      mountainHeight: Math.max(.2, Math.min(.45, (1 - horizon - 156 / height) / .93))
    };
  }

  /* đứng xa, thấy cả dãy núi của Tủ sách, tâm nhìn ở x */
  function shelfCamera(x, railWidth = 0) {
    const f = frameSize(railWidth);
    return {
      x,
      zoom: 1,
      horizon: f.horizon,
      anchorX: .5 + f.rail * .3 / f.aspect,
      mountainHeight: f.mountainHeight,
      gap: f.gap,
      lift: .055,
      depth: 0
    };
  }

  /* đứng gần hòn núi của cuốn thứ i; horizon là mép nước, clearTop là phần trên của khung hình
     dành cho chữ (cửa sổ hẹp thì núi nằm dưới chữ, không đứng cạnh) */
  function bookCamera(i, horizon, clearTop = 0) {
    const f = frameSize();
    const narrow = clearTop > 0;
    const top = Math.max(.38, layer().placeBook(i).summit);
    const room = narrow ? 1 - horizon - clearTop : 1 - horizon - .075;
    const zoom = Math.max(.12, Math.min(narrow ? 1.25 : 2.1, room / (f.mountainHeight * top)));
    return { x: i * f.gap, zoom, horizon, anchorX: narrow ? .64 : .735, mountainHeight: f.mountainHeight, gap: f.gap, lift: .030, depth: 0 };
  }

  /* chụp lại góc máy và ánh sáng, để đi mượt từ chỗ này sang chỗ khác */
  const VIEW_KEYS = [ "discX", "discY", "discRadius", "discAlpha", "farAlpha", "storkHeight", "mist", "lotus" ];
  const CAMERA_KEYS = [ "x", "zoom", "horizon", "anchorX", "mountainHeight", "lift", "depth" ];

  function takeView() {
    /* có màn không đặt hai số này, trộn vào sẽ ra NaN; đây là giá trị mà lớp vẽ vẫn tự hiểu */
    const view = { camera: { lift: .055, depth: 0, ...painter.camera } };
    VIEW_KEYS.forEach(key => view[key] = painter[key]);
    return view;
  }

  function blendViews(from, to, t) {
    CAMERA_KEYS.forEach(key => painter.camera[key] = mix(from.camera[key], to.camera[key], t));
    VIEW_KEYS.forEach(key => painter[key] = mix(from[key], to[key], t));
  }

  const state = () => painter;
  const layer = () => (usesStill() ? still : painter);

  window.LandscapeView = {
    show,
    hide,
    state,
    layer,
    requestDraw,
    wake,
    playTransition,
    dropTransition,
    finishTransitions,
    isPlaying,
    isCovering,
    isMoving,
    isResting,
    isShown: () => shown,
    turnTheme,
    usesStill: () => painter !== null && usesStill(),
    drawCount: () => drawCount,
    frameSize,
    shelfCamera,
    bookCamera,
    takeView,
    blendViews,
    clamp01,
    mix,
    easeInOut
  };
})();

/* ==========================================================================
   Dải tranh ở đầu mỗi màn (DESIGN §2.1, §2.5)
   Tên màn đứng trên trời, dòng Việc tiếp theo nằm trên mặt nước, phần còn lại là
   một tờ giấy che tranh. Trang viết có tranh cao hơn (.page-head mang data-chapter). Riêng Tổng quan sách (.ov-screen) có tranh nửa màn hình: máy quay đứng
   gần hòn núi, cuộn xuống là đi xuống nước, không có tờ giấy chung.
   Dải đo theo chỗ đứng thật của hai khối chữ ấy, nên các màn chỉ cần dựng .page-head và .next như thường:
     setVisible(on)      có dải tranh hay không (màn đăng nhập thì không)
     setBook(overview)   hòn núi là cuốn sách đang mở
     holdAct(on)         có hồi vừa khép: Tổng quan tạm vẽ núi lúc chưa có ngọn của hồi ấy
     addsPeak()          hồi vừa khép có thêm một ngọn cho hòn núi hay không
     closeAct(options)   cảnh khép hồi, ngọn núi mới lên mực giữa màn; trả về false khi màn chưa sẵn sàng
     yield()             nhường tranh cho màn dùng cả màn hình (LandscapeFull)
     sync()              đo lại chỗ đứng của chữ rồi đặt tranh theo
   ========================================================================== */
(function() {
  "use strict";

  const V = window.LandscapeView;
  const root = document.documentElement;

  /* chưa có dòng Việc tiếp theo thì vẫn chừa một dải nước mỏng */
  const BARE_WATER = 34;
  const REST_AFTER = 2;
  const SUN_SECONDS = 1.1;
  const SCREEN_SECONDS = .85;
  /* từ màn không có tranh (đăng nhập) vào thì tờ giấy còn trượt từ dưới lên */
  const ARRIVE_SECONDS = 1.2;

  /* Tổng quan: cuộn quá hai lần bề cao cửa sổ thì chỉ còn nước, không xuống sâu thêm */
  const DEEPEST = 2;
  /* mỗi cuốn sách vẽ nhiều nhất tám ngọn (landscape_mountain.js) */
  const MAX_PEAKS = 8;
  const CLOSE_ACT_SECONDS = 7;

  const SCREENS = [ "overview", "write", "findings", "characters", "world", "plot_ledger", "story_events", "ai_calls", "presets_book", "settings_book", "shelf", "tools", "presets_global", "settings_global" ];

  /* Mỗi màn đứng ở một góc riêng của vịnh, cảnh vật nói lên việc của màn ấy. Màn không có tên ở đây thì chỉ có núi và thuyền.
     [hình, cách mép phải, thấp hơn mép nước (số âm là bay trên trời), bề cao, lật], đơn vị: bề cao cửa sổ; "land" là doi đất, thêm bề ngang */
  const CORNERS = {
    /* làng chài */
    characters: [ [ "float_house", -.055, .018, .052 ], [ "float_house", -.145, .030, .062, true ], [ "raft", -.225, .046, .036 ], [ "float_house", -.655, .007, .024 ], [ "float_house", -.700, .006, .019, true ] ],
    /* đình làng, cây đa, hàng cau; ngọn tháp ở xa */
    world: [ [ "land", -.085, .022, .012, false, .125 ], [ "hall", -.090, .024, .050 ], [ "banyan", -.030, .023, .082 ], [ "areca", -.140, .023, .070 ], [ "land", -.680, .007, .006, false, .045 ], [ "tower", -.680, .0072, .046 ] ],
    /* đoàn thuyền buồm nối nhau ra khơi */
    plot_ledger: [ [ "sail", -.065, .030, .104 ], [ "sail", -.160, .017, .062 ], [ "sail", -.650, .010, .042 ], [ "sail", -.715, .0075, .031 ], [ "sail", -.765, .006, .023 ] ],
    /* đàn cò bay theo ngày tháng, qua bụi tre bên bờ */
    story_events: [ ...[ 0, 1, 2, 3, 4, 5, 6 ].map(i => [ "stork", -.640 - Math.abs(i - 2) * .026, -.105 - (i - 2) * .010, .024, true ]), [ "land", -.055, .026, .010, false, .080 ], [ "bamboo", -.035, .027, .098 ], [ "bamboo", -.085, .027, .074, true ] ],
    /* bè câu soi nước, con cò đứng rình trong lau sậy */
    findings: [ [ "raft", -.130, .036, .046 ], [ "reeds", -.020, .064, .125 ], [ "egret", -.078, .058, .050 ] ],
    /* thả diều gửi tin đi */
    ai_calls: [ [ "kite", -.085, -.080, .062 ], [ "kite", -.660, -.085, .040, true ], [ "sail", -.060, .014, .046 ] ],
    /* rặng tre, hàng cau giữ nếp làng */
    presets_book: [ [ "land", -.075, .026, .012, false, .110 ], [ "bamboo", -.030, .027, .105 ], [ "bamboo", -.080, .027, .082, true ], [ "areca", -.125, .027, .078 ] ],
    settings_book: [ [ "float_house", -.080, .026, .062 ], [ "raft", -.170, .044, .036 ] ],
    /* bốn màn chung không có núi của sách nên cảnh lớn hơn */
    shelf: [ [ "reeds", -.050, .066, .160 ], [ "egret", -.135, .058, .062 ], [ "sail", -.290, .015, .066 ], [ "sail", -.215, .011, .046 ] ],
    tools: [ [ "raft", -.105, .046, .054 ], [ "float_house", -.205, .022, .058 ], [ "float_house", -.275, .015, .040, true ] ],
    presets_global: [ [ "land", -.125, .030, .014, false, .170 ], [ "bamboo", -.045, .032, .125 ], [ "bamboo", -.110, .032, .100, true ], [ "areca", -.170, .032, .095 ], [ "hall", -.225, .031, .050 ] ],
    settings_global: [ [ "float_house", -.100, .030, .076 ], [ "float_house", -.215, .019, .050, true ], [ "raft", -.300, .040, .036 ] ]
  };

  let area = null;
  let container = null;
  let corner = [];
  let leftCorner = [];
  let visible = false;
  let shown = false;
  /* full là núi đúng số liệu, picture là núi đang vẽ; hai thứ chỉ khác nhau lúc chờ cảnh khép hồi */
  let full = null;
  let picture = null;
  let heldHash = null;
  let isClosingAct = false;
  let place = null;
  let arrival = null;
  let fromPlainScreen = false;
  let syncId = 0;
  let sizes = null;
  let portraitsDue = false;
  const portraits = new Map();
  const watched = new Set();

  const isShowing = el => Boolean(el && el.offsetParent);

  function findHead() {
    /* trang viết và màn duyệt dàn ý cùng nằm trong trang, mỗi lúc hiện một màn */
    const own = [ ...container.querySelectorAll(".page-head") ].find(isShowing);
    if (own) {
      return own;
    }
    const reader = document.getElementById("page-header");
    return isShowing(reader) ? reader : null;
  }

  function watch(...elements) {
    for (const el of elements) {
      if (el && !watched.has(el)) {
        watched.add(el);
        sizes.observe(el);
      }
    }
    for (const el of watched) {
      if (!el.isConnected) {
        watched.delete(el);
        sizes.unobserve(el);
      }
    }
  }

  /* ---------- đo chữ ---------- */

  const findWordsRight = (head, selector) => Math.max(0, ...[ ...head.querySelectorAll(selector) ].map(el => {
    const words = document.createRange();
    words.selectNodeContents(el);
    return words.getBoundingClientRect().right;
  }));

  function sync() {
    cancelAnimationFrame(syncId);
    syncId = 0;
    if (!area) {
      return;
    }
    if (isClosingAct) {
      if (visible && place.hash === window.location.hash) {
        return;
      }
      /* đã sang màn khác giữa cảnh */
      V.finishTransitions();
    }
    if (heldHash !== window.location.hash) {
      heldHash = null;
    }
    picture = heldHash ? withoutNewPeak(full) : full;
    const head = visible ? findHead() : null;
    if (window.LandscapeFull?.holds(Boolean(head))) {
      area.dataset.strip = "full";
      return;
    }
    if (!visible) {
      area.dataset.strip = "off";
      fromPlainScreen = true;
      cover();
      return;
    }
    if (!head) {
      /* màn đang nạp thì giữ nguyên dải cũ; chế độ tập trung giấu đầu màn thì cả màn là giấy */
      const hiddenOnPurpose = container.querySelector(".page-head");
      if (area.dataset.strip === "half") {
        area.style.removeProperty("--strip-h");
      }
      area.dataset.strip = hiddenOnPurpose ? "off" : "waiting";
      if (hiddenOnPurpose) {
        cover();
      }
      return;
    }
    const overview = head.closest(".ov-screen");
    const next = !overview && [ ...container.querySelectorAll(".next") ].find(isShowing) || null;
    area.dataset.strip = overview ? "half" : next ? "on" : "bare";
    if (next) {
      paintFoot();
    }
    const areaBox = area.getBoundingClientRect();
    const headBox = head.getBoundingClientRect();
    const nextBox = next?.getBoundingClientRect();
    const shore = nextBox ? nextBox.top : headBox.bottom;
    const bottom = nextBox ? nextBox.bottom : headBox.bottom + BARE_WATER;
    area.style.setProperty("--strip-h", `${Math.round(bottom - areaBox.top)}px`);
    watch(head, next);
    head.dataset.onLandscape = "sky";
    if (next) {
      next.dataset.onLandscape = "water";
    }
    const right = areaBox.right;
    const done = Boolean(next?.classList.contains("calm") && next.dataset.ruleId === "nothing");
    const before = place;
    place = { shore: shore + window.scrollY, bottom: bottom + window.scrollY, right, done, hash: window.location.hash };
    if (head.dataset.chapter) {
      place.chapter = { number: Number(head.dataset.chapter), actPart: Number(head.dataset.actPart) };
    }
    if (overview) {
      const box = overview.getBoundingClientRect();
      const buttons = head.querySelector(".head-row").lastElementChild.getBoundingClientRect();
      place.half = { left: box.left, top: box.top + window.scrollY, words: buttons.bottom + window.scrollY, wordsRight: findWordsRight(head, ".crumbs, .page-title, .ov-about") };
    } else {
      place.wordsOnSky = findWordsRight(head, ".crumbs, .page-title, .head-row");
      place.wordsOnWater = nextBox ? nextBox.right : 0;
    }
    portraitsDue = true;
    paint(before);
  }

  /* hình cuối tờ giấy, đổi theo nền; khi nào hiện là do CSS (.paper-sheet::after).
     Đợi máy quay dừng mới vẽ, để lúc đổi màn không khựng. */
  let footNight = null;
  function paintFoot(wait = ARRIVE_SECONDS + .2) {
    const night = document.documentElement.dataset.theme === "dark";
    if (night === footNight) {
      return;
    }
    footNight = night;
    setTimeout(async () => {
      const url = await window.LandscapeProps.footSceneUrl(night);
      if (night === footNight) {
        area.style.setProperty("--foot-scene", `url(${url})`);
        area.dataset.foot = "ready";
      }
    }, wait * 1000);
  }

  function requestSync() {
    if (!syncId) {
      syncId = requestAnimationFrame(sync);
    }
  }

  /* ---------- đặt tranh ---------- */

  function cover() {
    place = null;
    if (shown) {
      shown = false;
      V.hide();
    }
  }

  /* màn dùng cả bức tranh tự đặt tranh, dải thôi giữ */
  function yieldPicture() {
    place = null;
    shown = false;
    fromPlainScreen = false;
    corner = [];
    /* mở thẳng một màn như thế thì tranh còn chưa khởi động */
    if (V.state()) {
      V.state().corner = corner;
    }
  }

  function paint(before) {
    /* vừa rời một màn dùng cả bức tranh thì đi tiếp từ góc nhìn của màn ấy */
    const left = window.LandscapeFull?.release() || null;
    if (!shown) {
      shown = true;
      V.show({ restAfter: REST_AFTER, onDraw: drawOnPaper, wakesOn: event => event.clientY + window.scrollY < (place?.bottom || 0) });
      before = null;
    }
    const s = V.state();
    const isSameScreen = before && before.hash === place.hash;
    const from = left || (before && !isSameScreen ? V.takeView() : null);
    const f = V.frameSize();
    if (!isSameScreen) {
      leftCorner = corner;
    }
    const isNewPicture = left ? takeOver(s, left, f.gap) : setPicture(s);
    if (place.half) {
      placeHalf(s, f);
      if (!isSameScreen) {
        V.wake();
      }
      arrive(from, isNewPicture);
      return;
    }
    const narrow = window.innerWidth <= 900;
    const sky = place.shore;
    const mountain = window.LandscapeMountain;
    const right = place.right / f.height;
    let top = .7;
    let lean = 0;
    let foot = -.4;
    if (picture) {
      const peaks = mountain.layoutBookPeaks(picture);
      const summit = mountain.findSummit(peaks.peaks, picture.chapterCount);
      top = summit.top || .7;
      lean = summit.topX - peaks.aspect / 2;
      foot = Math.min(...peaks.peaks.filter(q => q.act || !picture.chapterCount).map(q => q.x - q.w)) - peaks.aspect / 2;
    }
    let zoom = Math.max(.05, (sky - 14) / f.height / (f.mountainHeight * top));
    let peakX = right - (narrow ? .17 : .30);
    let sunX = peakX - (narrow ? .17 : .27);
    let radius = (narrow ? 15 : 19) / f.height;
    let x = .35 + Math.max(0, SCREENS.indexOf(_getActiveNavKeyFromHash(place.hash))) * .55;
    let high = sky / f.height * .5;
    if (place.chapter) {
      /* đầu chương: tranh cao hơn, mỗi chương lệch đi một chút; mặt trời xuống dần tới chương cuối của hồi */
      const { number, actPart } = place.chapter;
      const shift = number * .618 % 1 - .5;
      zoom *= .84 + .12 * shift;
      peakX = right * (narrow ? .80 : .775) + .10 * shift;
      radius = Math.min(narrow ? .042 : .052, sky / f.height * .22);
      sunX = Math.max(right * (narrow ? .50 : .52), peakX + (foot - lean) * f.mountainHeight * zoom - radius - .02);
      x += number * .13;
      high = V.mix(Math.max(radius + .06, sky / f.height - radius - .045), radius + .004, Math.pow(actPart, .8));
    }
    place.horizon = 1 - sky / f.height;
    Object.assign(s, {
      reveal: 1, mist: .55, propsAlpha: 1, waterSpeed: 1, storkHeight: 1.2, clearLeft: sunX - radius - .12, extraLanterns: [], hideBookLanterns: true,
      inkRise: null, discFront: 0, halfShift: 0, discX: sunX / f.aspect, discRadius: radius, discAlpha: 1,
      farAlpha: .42, lotus: 0, carp: 1, bookAlpha: { 0: 1 }, activeBoat: { x: sunX + (narrow ? .10 : .13), y: .030, h: .048, alpha: 1 }
    });
    s.drum.alpha = 0;
    s.camera = {
      x, zoom, anchorX: (peakX - lean * f.mountainHeight * zoom + x * zoom) / f.aspect,
      mountainHeight: f.mountainHeight, gap: f.gap, horizon: place.horizon, lift: .030, depth: 0
    };
    area.style.setProperty("--strip-clear", `${Math.round(f.height * (right - sunX + radius) + 16)}px`);
    standCorner(s, f, right, narrow);
    const low = radius + .002;
    const target = place.done ? low : high;
    if (isSameScreen && before.done !== place.done) {
      moveSun(s, before.done ? low : high, target);
    } else if (!isSameScreen || !V.isPlaying("strip_sun")) {
      s.discY = target;
    }
    if (!isSameScreen) {
      V.wake();
    }
    arrive(from, isNewPicture);
  }

  /* đổi chỗ đứng trên màn thành chỗ đứng trong vịnh, để máy quay đi ngang thì cảnh vật trôi theo đúng xa gần */
  function standCorner(s, f, right, narrow) {
    const eye = window.LandscapePainter.EYE_DISTANCE;
    const c = s.camera;
    const items = place.chapter ? [] : CORNERS[_getActiveNavKeyFromHash(place.hash)] || [];
    corner = items.map(([ name, fromRight, down, h, flip = false, land ], i) => {
      const x = right + fromRight * (narrow ? .62 : 1);
      const half = land ? land : h * window.LandscapeProps.PROPS[name === "stork" ? "stork0" : name].ratio / 2;
      /* chừa chỗ có chữ: tên màn ở trên trời, dòng Việc tiếp theo ở dưới nước */
      const words = down > .012 ? place.wordsOnWater : place.wordsOnSky;
      if (x - half < words / f.height + .03) {
        return null;
      }
      const k = down > 0 ? down / c.lift : c.zoom * .6;
      return {
        name, flip, x: c.x + (x - f.aspect * c.anchorX) / k, y: down > 0 ? -.002 / k : c.lift - down / k, z: eye / k - eye / c.zoom, h: h / k, land: land && land / k,
        up: down < 0, still: !/sail|raft|float_house|kite|stork/.test(name), flap: name === "stork" ? i : undefined, haze: V.clamp01(.020 - Math.abs(down), 0, .028), alpha: 1
      };
    }).filter(Boolean);
    s.corner = corner;
  }

  function arrive(from, isNewPicture) {
    onScroll();
    if (from || fromPlainScreen) {
      changeScreen(from, isNewPicture);
    } else if (arrival) {
      arrival.to = V.takeView();
    }
  }

  /* ---------- Tổng quan: nửa màn hình ---------- */

  function placeHalf(s, f) {
    const { shore, half } = place;
    place.horizon = 1 - shore / f.height;
    /* cửa sổ đứng thì chữ chiếm hết bề ngang, núi thu nhỏ lại cho vừa khoảng trời bên dưới chữ */
    const narrow = f.aspect < 1.15;
    const camera = V.bookCamera(0, place.horizon, narrow ? (half.words + 14) / f.height : 0);
    const radius = narrow ? .050 : .058;
    let left = -.4;
    place.peaks = null;
    if (picture) {
      place.peaks = window.LandscapeMountain.layoutBookPeaks(picture);
      if (!narrow) {
        standBesideWords(camera, f);
      }
      const main = place.peaks.peaks.filter(q => q.act || !picture.chapterCount);
      left = Math.min(...main.map(q => q.x - q.w)) - place.peaks.aspect / 2;
    }
    const sunX = f.aspect * camera.anchorX + left * camera.mountainHeight * camera.zoom - radius - .02;
    Object.assign(s, {
      reveal: 1, mist: 1, propsAlpha: 1, waterSpeed: 1, storkHeight: .47, clearLeft: half.wordsRight / f.height, extraLanterns: [], hideBookLanterns: true,
      inkRise: null, discFront: 0, halfShift: 0, discAlpha: 1, farAlpha: .62, lotus: 0, carp: 1, bookAlpha: { 0: 1 }, activeBoat: null,
      discX: Math.max(half.left / f.height + .16, sunX) / f.aspect, discY: radius + .005, discRadius: radius
    });
    s.drum.alpha = 0;
    s.camera = camera;
    corner = s.corner = [];
  }

  /* sách nhiều hồi thì núi rất rộng: dời sang phải, vẫn không đủ chỗ thì thu nhỏ, để không nằm sau chữ */
  function standBesideWords(camera, f) {
    const { peaks, aspect } = place.peaks;
    const rock = peaks.filter(q => !q.sketch);
    const left = aspect / 2 - Math.min(...rock.map(q => q.x - q.w));
    const right = Math.max(...rock.map(q => q.x + q.w)) - aspect / 2;
    const from = place.half.wordsRight / f.height + .02;
    const size = Math.min(camera.mountainHeight * camera.zoom, (place.right / f.height - from) / (left + right));
    camera.zoom = size / camera.mountainHeight;
    camera.anchorX = Math.max(camera.anchorX, (from + left * size) / f.aspect);
  }

  /* chân dung núi ở đầu mỗi hồi và tên hồi trên đỉnh núi đi theo đúng bức tranh đang vẽ */
  function drawOnPaper(layer) {
    if (!place) {
      return;
    }
    /* đang chạy cảnh thì để dành, cảnh xong mới vẽ, cho cảnh khỏi khựng */
    if (portraitsDue && !V.isPlaying()) {
      portraitsDue = !fillPortraits(layer);
    }
    if (place.half) {
      placePeakLabels(layer);
    }
  }

  /* mỗi khung hình chỉ vẽ thêm một chân dung, để cảnh mở sách không khựng; trả về true khi đã đủ */
  function fillPortraits(layer) {
    const night = root.dataset.theme === "dark";
    let complete = true;
    let hasDrawn = false;
    for (const img of container.querySelectorAll("img[data-act]")) {
      const act = (Number(img.dataset.act) - 1) % MAX_PEAKS + 1;
      const isDrawn = picture && Number(img.dataset.act) <= picture.actCount;
      const key = isDrawn ? [ V.usesStill(), picture.id, picture.chapterCount, picture.actCount, act, night ].join() : `sketch,${night}`;
      if (!portraits.get(key) && !hasDrawn) {
        portraits.set(key, isDrawn ? layer.drawActPortrait(picture, act, night) : window.LandscapeStill.mountainSketchUrl(night));
        hasDrawn = Boolean(portraits.get(key));
      }
      const url = portraits.get(key);
      complete = complete && Boolean(url);
      if (url && img.getAttribute("src") !== url) {
        img.src = url;
      }
      img.classList.toggle("is-sketch", !isDrawn);
    }
    if (hasDrawn && !complete) {
      V.requestDraw();
    }
    return complete;
  }

  function placePeakLabels(layer) {
    const labels = [ ...container.querySelectorAll(".peak-label") ];
    if (!labels.length || !place.peaks) {
      return;
    }
    const { peaks, aspect } = place.peaks;
    const v = layer.placeBook(0);
    const H = window.innerHeight;
    const taken = [];
    /* hồi mới nhất được giữ chỗ trước; tên nào đè lên tên khác, lên chữ của màn hay lên ngọn cao hơn thì ẩn */
    for (const label of labels.reverse()) {
      const n = peaks.find(q => q.act === Number(label.dataset.act));
      if (!n) {
        label.hidden = true;
        continue;
      }
      label.hidden = false;
      const hides = side => peaks.some(q => q !== n && !q.sketch && q.y + q.h > n.y + n.h + .01 && (q.x - n.x) * side > 0 && (q.x - n.x) * side < .26);
      const isLeft = hides(1) && !hides(-1);
      label.classList.toggle("is-left", isLeft);
      const x = (v.x + (n.x - aspect / 2) * v.height) * H;
      const y = (1 - v.base - (n.y + n.h) * v.height) * H - 44;
      const w = label.offsetWidth;
      const box = { left: isLeft ? x - w : x, top: y, right: isLeft ? x : x + w, bottom: y + 46 };
      const room = area.getBoundingClientRect();
      const middle = (box.left + box.right) / 2 / H;
      const isOnRock = peaks.some(q => q !== n && !q.sketch && q.y + q.h > n.y + n.h && Math.abs(middle - v.x - (q.x - aspect / 2) * v.height) < q.w * 1.1 * v.height);
      const isFree = !isOnRock && box.left > place.half.wordsRight + 8 && box.right < room.right - 8 && box.top + window.scrollY > room.top + window.scrollY + 8 &&
        !taken.some(t => t.left < box.right + 6 && t.right > box.left - 6 && t.top < box.bottom && t.bottom > box.top);
      if (isFree) {
        taken.push(box);
      }
      label.style.visibility = isFree ? "" : "hidden";
      label.style.transform = `translate(${(box.left - place.half.left).toFixed(1)}px, ${(y + window.scrollY - place.half.top).toFixed(1)}px)`;
    }
  }

  /* Đổi màn: chữ hiện trước trong khoảng một phần ba giây, máy quay đi tới chỗ mới sau.
     Chỉ đổi độ mờ nên màn mới bấm được ngay; bấm hay gõ phím là tới thẳng đích. */
  function changeScreen(from, isNewPicture) {
    const slides = fromPlainScreen;
    const old = leftCorner;
    const company = from?.company || null;
    const sheet = area.querySelector(".paper-sheet");
    const s = V.state();
    fromPlainScreen = false;
    arrival = { to: V.takeView() };
    V.playTransition("screen", slides ? ARRIVE_SECONDS : SCREEN_SECONDS, u => {
      if (from) {
        V.blendViews(from, arrival.to, V.easeInOut(u));
      }
      if (isNewPicture) {
        s.bookAlpha = { 0: u };
      }
      /* góc cũ tan vào sương, góc mới hiện dần */
      s.corner = u < 1 ? [ ...old.map(q => ({ ...q, alpha: 1 - V.clamp01(u, 0, .6) })), ...corner.map(q => ({ ...q, alpha: V.clamp01(u, .25, 1) })) ] : corner;
      company?.forEach(({ i, alpha }) => s.bookAlpha[i] = u < 1 ? alpha * (1 - V.clamp01(u, 0, .5)) : 0);
      container.style.opacity = u < 1 ? V.mix(.15, 1, V.clamp01(u / .4)) : "";
      /* tờ giấy còn ở dưới thì cắt phần thò ra, kẻo trang dài gấp đôi và thanh cuộn co giãn */
      area.style.overflowY = slides && u < 1 ? "clip" : "";
      sheet.style.transform = slides && u < 1 ? `translateY(${(1 - V.easeInOut(u)) * 100}%)` : "";
    }, () => {
      arrival = null;
      if (company) {
        s.setBooks(picture ? [ { ...picture } ] : []);
        s.bookAlpha = { 0: 1 };
      }
      onScroll();
    });
  }

  /* hết việc thì mặt trời xuống chạm bóng của nó, có việc lại thì lên */
  function moveSun(s, from, to) {
    let touched = to > from;
    V.playTransition("strip_sun", SUN_SECONDS, u => {
      s.discY = V.mix(from, to, V.easeInOut(u));
      if (!touched && u > .8 && u < 1) {
        touched = true;
        s.addRipple(s.discX * s.aspect, s.camera.horizon - .015, -1);
      }
    });
  }

  /* Từ Tủ sách vào sách: cuốn được mở giữ nguyên chỗ, các hòn núi khác mờ dần rồi mới bỏ.
     slot là chỗ đứng của núi trong dãy, tính từ cuốn đang mở. */
  function takeOver(s, left, gap) {
    const at = left.books.findIndex(b => b.id === picture?.id);
    const center = at >= 0 ? left.books[at].slot ?? at : Math.round(left.camera.x / gap);
    const others = left.books.map((b, i) => ({ book: { ...b, slot: (b.slot ?? i) - center }, alpha: left.bookAlpha[i] ?? 1 })).filter((q, i) => i !== at);
    const first = picture ? 1 : 0;
    left.camera.x -= center * gap;
    left.company = others.map((q, i) => ({ i: i + first, alpha: q.alpha }));
    s.setBooks([ ...(picture ? [ { ...picture } ] : []), ...others.map(q => q.book) ]);
    return at < 0;
  }

  function setPicture(s) {
    const now = s.books[0] || null;
    const isNew = now?.id !== picture?.id;
    if (JSON.stringify(now) !== JSON.stringify(picture)) {
      if (now && picture && now.id === picture.id) {
        s.setBooks([]);
      }
      s.setBooks(picture ? [ { ...picture } ] : []);
    }
    return isNew;
  }

  /* tranh cuộn cùng trang; phần đã bị giấy che thì không vẽ */
  function onScroll() {
    if (!shown || !place || arrival || isClosingAct) {
      return;
    }
    const s = V.state();
    const height = window.innerHeight;
    const y = window.scrollY;
    const wasCovered = s.coveredPart >= 1;
    s.camera.horizon = place.half ? halfHorizon() : place.horizon + y / height;
    s.coveredPart = place.half ? 0 : Math.max(0, Math.min(1, 1 - (place.bottom + 20 - y) / height));
    if (!wasCovered || s.coveredPart < 1) {
      V.requestDraw();
    }
  }

  const halfHorizon = () => place.horizon + Math.min(DEEPEST, window.scrollY / window.innerHeight);

  /* ---------- Tổng quan: cảnh khép hồi ---------- */

  const addsPeak = () => Boolean(full && full.actCount >= 1 && full.actCount <= MAX_PEAKS);

  /* hòn núi lúc chưa có ngọn của hồi mới nhất; sách mới có một hồi thì còn là nét phác */
  function withoutNewPeak(b) {
    if (!addsPeak()) {
      return b;
    }
    return b.actCount > 1 ? { ...b, actCount: b.actCount - 1 } : { ...b, actCount: 0, chapterCount: 0 };
  }

  function holdAct(on) {
    heldHash = on ? window.location.hash : null;
    requestSync();
  }

  /* máy quay đứng chính diện hòn núi, thấy đủ mọi ngọn; mặt trời ở cao bên trái */
  function closeActView(home, f) {
    const { peaks, aspect } = place.peaks;
    const rock = peaks.filter(q => !q.sketch);
    const halfWidth = Math.max(...(rock.length ? rock : peaks).map(q => Math.abs(q.x - aspect / 2) + q.w));
    const left = area.getBoundingClientRect().left / f.height;
    const room = f.aspect - left;
    const middle = left + room / 2;
    const horizon = .40;
    const size = Math.min(1.9 * f.mountainHeight, (1 - horizon - .07) / V.layer().placeBook(0).summit, (room / 2 - .02) / halfWidth);
    return {
      ...home,
      camera: { ...home.camera, zoom: size / home.camera.mountainHeight, horizon, anchorX: middle / f.aspect },
      discX: (middle - .62 * Math.min(1, f.aspect / 2.1)) / f.aspect, discY: .40, discRadius: .064
    };
  }

  function makeActLabel(title, note) {
    const label = document.createElement("div");
    label.className = "act-label";
    const words = document.createElement("p");
    words.className = "act-closed";
    words.setAttribute("role", "status");
    const skip = document.createElement("p");
    skip.className = "trip-skip";
    skip.setAttribute("aria-hidden", "true");
    skip.textContent = _uiGetMessage("sh_skip").title;
    label.append(words, skip);
    document.body.appendChild(label);
    const big = document.createElement("b");
    big.textContent = title;
    words.append(big);
    if (note) {
      const small = document.createElement("span");
      small.textContent = note;
      words.append(small);
    }
    return { label, words, skip };
  }

  /* onStart(plays) chạy đúng lúc cảnh bắt đầu; tranh đứng yên thì không có cảnh, plays là false.
     onEnd chạy khi cảnh xong hay bị bỏ qua */
  function closeAct({ title, note, onStart, onEnd }) {
    if (!shown || !place?.half || place.hash !== window.location.hash || syncId || isClosingAct || V.isPlaying()) {
      return false;
    }
    const s = V.state();
    if (!V.isMoving()) {
      holdAct(false);
      onStart(false);
      return true;
    }
    if (s.hasPendingTiles || document.hidden) {
      return false;
    }
    onStart(true);
    const f = V.frameSize();
    const from = V.takeView();
    const grows = addsPeak();
    heldHash = null;
    picture = full;
    s.setBooks([ { ...picture } ]);
    const oldTile = s.replaceTile(s.books[0]);
    placeHalf(s, f);
    const home = V.takeView();
    const near = closeActView(home, f);
    const low = near.discRadius + .004;
    const { label, words, skip } = makeActLabel(title, note);
    const rippleTimes = [ .9, 2.4 ];
    let hasScrolled = false;
    isClosingAct = true;
    V.playTransition("close_act", CLOSE_ACT_SECONDS, u => {
      const t = u * CLOSE_ACT_SECONDS;
      const { clamp01, easeInOut } = V;
      if (!hasScrolled && t > .5) {
        hasScrolled = true;
        window.scrollTo(0, 0);
      }
      /* núi đã đủ tám ngọn thì tan đi rồi cả hòn núi lên mực lại */
      const rise = clamp01(t, 1.2, 4);
      s.inkRise = grows || t > 1.2 ? { i: 0, u: rise, oldTile: grows ? oldTile : null } : null;
      s.bookAlpha = { 0: grows || t > 1.2 ? 1 : 1 - clamp01(t, 0, 1.1) };
      if (t < 5.6) {
        V.blendViews(from, near, easeInOut(clamp01(t, 0, 1.4)));
        s.discY -= (near.discY - low) * easeInOut(clamp01(t, 1.6, 4.4));
      } else {
        home.camera.horizon = halfHorizon();
        V.blendViews({ ...near, discY: low }, home, easeInOut(clamp01(t, 5.6, 7)));
      }
      if (u < 1 && t > rippleTimes[0]) {
        rippleTimes.shift();
        const at = V.layer().placeBook(0);
        s.addRipple(at.x, at.base - .02, 1);
      }
      words.style.opacity = clamp01(t, 2.6, 3.4) * (1 - clamp01(t, 5.2, 5.7));
      skip.style.opacity = t > .5 && t < 5.9 ? .85 : 0;
      /* để rất mờ thay vì tắt hẳn, máy khỏi phải vẽ lại cả trang chữ lúc hiện lại */
      container.style.opacity = u < 1 ? Math.max(.004, 1 - clamp01(t, 0, .5), clamp01(t, 6.2, 7)) : "";
    }, () => {
      label.remove();
      if (oldTile) {
        s.deleteTile(oldTile);
      }
      s.inkRise = null;
      isClosingAct = false;
      requestSync();
      onEnd?.();
    }, { blocking: true });
    return true;
  }

  /* ---------- sách đang mở ---------- */

  function setBook(overview) {
    const book = overview?.book;
    const counts = overview?.progress_counts || {};
    full = book ? window.LandscapeMountain.mountainOf({
      id: book.id, written: counts.written_chapter_count, planned: counts.planned_total_chapters, act: counts.current_act_number
    }) : null;
    requestSync();
  }

  function setVisible(on) {
    visible = on;
    sync();
  }

  /* ---------- hoa đăng trên mặt nước, cho dòng đang chờ bạn ---------- */

  function drawLantern() {
    /* mặt nước ở cả hai nền đều sẫm nên hoa đăng trên nước luôn thắp sáng; trên giấy thì theo nền */
    root.style.setProperty("--next-lantern", `url(${window.LandscapeProps.propImageUrl("lantern", true, 100)})`);
    root.style.setProperty("--paper-lantern", `url(${window.LandscapeProps.propImageUrl("lantern", root.dataset.theme === "dark", 140)})`);
  }

  function start() {
    area = document.getElementById("content-area");
    container = document.getElementById("app-root");
    sizes = new ResizeObserver(requestSync);
    sizes.observe(area);
    new MutationObserver(requestSync).observe(container, { childList: true, subtree: true });
    new MutationObserver(requestSync).observe(document.getElementById("app-shell"), { attributeFilter: [ "data-focus", "data-rail" ] });
    new MutationObserver(() => {
      drawLantern();
      portraitsDue = true;
      /* chưa vào màn có dải tranh thì chưa cần; cảnh đổi nền dài 1,9 giây */
      if (footNight !== null) {
        paintFoot(2.2);
      }
    }).observe(root, { attributeFilter: [ "data-theme" ] });
    window.addEventListener("resize", () => {
      if (isClosingAct) {
        V.finishTransitions();
      }
      requestSync();
    });
    /* phông tải xong thì chữ đổi bề ngang, núi phải đứng lại chỗ khác */
    document.fonts.addEventListener("loadingdone", requestSync);
    window.addEventListener("scroll", onScroll, { passive: true });
    drawLantern();
  }

  document.addEventListener("DOMContentLoaded", start);

  window.LandscapeStrip = { setVisible, setBook, holdAct, addsPeak, closeAct, sync, yield: yieldPicture };
})();

/* ==========================================================================
   Tranh cả màn hình cho Đăng nhập, Bắt đầu, Tủ sách (DESIGN §2.5)
   Màn thường dùng dải tranh ở đầu trang (LandscapeStrip); màn nào cần cả bức tranh thì:
     prepare()               gọi lúc bắt đầu nạp màn, để tờ giấy không hiện ra trước tranh
     open(element, options)  gọi khi chữ của màn đã nằm trong trang; options gồm:
         name                tên màn, cũng là giá trị data-landscape ở khung app để CSS dùng
         place(state, frame, element)  đặt tranh đúng chỗ của màn này; gọi lại khi đổi cỡ cửa sổ
         onDraw, restAfter, wakesOn    như LandscapeView.show
         onLeave()           dọn phần riêng của màn khi rời đi
     replace(element)        dựng lại chữ của chính màn ấy, tranh giữ nguyên
     refresh()               đặt lại tranh theo số liệu mới
     cancel()                nạp không được, màn quay về dải tranh thường
     openBook(options)       cảnh mở một cuốn từ Tủ sách
     raiseBook(options)      mốc tạo sách: hòn núi mới lên mực giữa sương
     release()               LandscapeStrip gọi khi màn mới lấy lại tranh; trả về góc nhìn vừa rời
   ========================================================================== */
(function() {
  "use strict";

  const V = window.LandscapeView;
  const { clamp01, mix, easeInOut } = V;
  const easeIn = t => t * t * t;
  const easeOut = t => 1 - Math.pow(1 - t, 3);

  /* mở app: giọt mực rơi, nở thành cánh cửa, hai nửa tách ra; đăng nhập xong thì vào thẳng đoạn hai nửa tách ra */
  const OPENING_SECONDS = 3.5;
  const DOOR_AT = 1.6;
  const SCREEN_SECONDS = 1.1;
  const BACK_SECONDS = 1.25;
  const OPEN_BOOK_SECONDS = 3.8;
  const RAISE_BOOK_SECONDS = 4.6;
  const FADE_SECONDS = .25;
  const DROP_RADIUS = .0085;
  const DROP_HEIGHT = .47;
  const OPENED_KEY = "novelapp_opened";

  let screen = null;
  let trip = null;
  let pendingHash = null;
  let opened = false;
  let resizeId = 0;

  const shell = () => document.getElementById("app-shell");
  const area = () => document.getElementById("content-area");
  const rail = () => document.getElementById("app-nav");

  /* mỗi lần mở app chỉ xem cảnh giọt mực một lần, tải lại trang thì không phải xem lại */
  function wasOpened() {
    try {
      return opened || sessionStorage.getItem(OPENED_KEY) === "1";
    } catch (_e) {
      return opened;
    }
  }

  function markOpened() {
    opened = true;
    try {
      sessionStorage.setItem(OPENED_KEY, "1");
    } catch (_e) {
      // Trình duyệt chặn sessionStorage
    }
  }

  /* ---------- vào, ra ---------- */

  function prepare() {
    pendingHash = window.location.hash;
    area().dataset.strip = "full";
    if (!screen) {
      shell().dataset.landscape = "waiting";
    }
  }

  /* đang giữ tranh hay không; màn mới có đầu màn thường thì nhả ra cho dải tranh */
  function holds(hasHead) {
    if (trip) {
      return !trip.landed;
    }
    if (pendingHash !== null && pendingHash === window.location.hash) {
      return true;
    }
    return Boolean(screen && (screen.element.isConnected || !hasHead));
  }

  function leave() {
    const old = screen;
    screen = null;
    old?.onLeave?.();
    if (!V.isShown()) {
      return null;
    }
    const s = V.state();
    const from = { ...V.takeView(), name: old ? old.name : "strip", halfShift: s.halfShift, books: s.books, bookAlpha: { ...s.bookAlpha } };
    V.finishTransitions();
    return from;
  }

  function open(element, options) {
    if (trip) {
      V.finishTransitions();
    }
    const show = () => V.show({ restAfter: options.restAfter, wakesOn: options.wakesOn, onDraw: options.onDraw });
    if (screen?.name === options.name) {
      screen = { ...options, element };
      show();
      place();
      return;
    }
    const from = leave();
    pendingHash = null;
    screen = { ...options, element };
    shell().dataset.landscape = options.name;
    area().dataset.strip = "full";
    window.LandscapeStrip.yield();
    show();
    place();
    enter(from);
  }

  function replace(element) {
    if (screen) {
      screen.element = element;
      place();
    }
  }

  function cancel() {
    pendingHash = null;
    if (!screen) {
      delete shell().dataset.landscape;
    }
    window.LandscapeStrip.sync();
  }

  function release() {
    if (!screen) {
      if (pendingHash !== window.location.hash) {
        pendingHash = null;
        delete shell().dataset.landscape;
      }
      return null;
    }
    pendingHash = null;
    const from = leave();
    delete shell().dataset.landscape;
    rail().querySelectorAll("[data-on-landscape]").forEach(el => delete el.dataset.onLandscape);
    return from;
  }

  /* ---------- đặt tranh ---------- */

  /* trạng thái gốc của bức tranh; mỗi màn chỉ ghi chỗ khác với gốc */
  function reset(s) {
    Object.assign(s, {
      reveal: 1, mist: 1, propsAlpha: 1, waterSpeed: 1, coveredPart: 0, storkHeight: .47, clearLeft: .10, corner: [], activeBoat: null, extraLanterns: [],
      hideBookLanterns: false, inkRise: null, discFront: 0, halfShift: 0, discAlpha: 1, farAlpha: 1, lotus: 1, lotusX: null, carp: 1, bookAlpha: {}, gate: 0
    });
    Object.assign(s.drum, { alpha: 0, hole: 0, mouth: 0, exit: 0, run: 0 });
  }

  function place() {
    const s = V.state();
    reset(s);
    screen.place(s, V.frameSize(railWidth()), screen.element);
    screen.horizon = s.camera.horizon;
    colorRail();
    onScroll();
    V.requestDraw();
  }

  function railWidth() {
    const box = rail().getBoundingClientRect();
    return box.left < 0 ? 0 : box.width;
  }

  /* biểu tượng nào của thanh bên nằm dưới mép nước thì lấy màu chữ trên nước */
  function colorRail() {
    const shore = (1 - screen.horizon) * window.innerHeight;
    for (const item of rail().querySelectorAll(".nav-item")) {
      const box = item.getBoundingClientRect();
      if (box.height) {
        item.dataset.onLandscape = box.top + box.height / 2 > shore ? "water" : "sky";
      }
    }
  }

  function refresh() {
    if (screen?.element.isConnected) {
      V.finishTransitions();
      place();
    }
  }

  /* màn dài hơn cửa sổ thì tranh cuộn cùng chữ */
  function onScroll() {
    if (screen && !trip && !V.isPlaying("enter")) {
      V.state().camera.horizon = screen.horizon + window.scrollY / window.innerHeight;
      V.requestDraw();
    }
  }

  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", () => {
    if (trip) {
      V.finishTransitions();
    }
    cancelAnimationFrame(resizeId);
    resizeId = requestAnimationFrame(refresh);
  });

  /* ---------- cảnh vào màn ---------- */

  function setTextOpacity(element, t) {
    element.style.opacity = t < 1 ? t : "";
  }

  function enter(from) {
    const { element, name } = screen;
    const s = V.state();
    const isDoor = name === "login";
    if (from?.name === "login") {
      markOpened();
      openDoor(DOOR_AT, from);
      return;
    }
    if (!isDoor && !from && !wasOpened()) {
      markOpened();
      openDoor(0, null);
      return;
    }
    if (!isDoor) {
      markOpened();
    }
    const to = V.takeView();
    const settle = keepExtras(s);
    if (from) {
      /* hòn núi của cuốn đang mở đứng yên một chỗ, các hòn khác hiện dần quanh nó */
      const known = from.books.findIndex(b => s.books.some(q => q.id === b.id));
      if (known >= 0) {
        const at = s.books.findIndex(q => q.id === from.books[known].id);
        from.camera.x += ((s.books[at].slot ?? at) - (from.books[known].slot ?? known)) * s.camera.gap;
      }
    }
    const oldIds = new Set(from ? from.books.map(b => b.id) : []);
    V.playTransition("enter", from?.name === "strip" ? BACK_SECONDS : SCREEN_SECONDS, u => {
      if (from) {
        V.blendViews(from, to, easeInOut(u));
      }
      settle(clamp01(u, .4, 1), i => (oldIds.has(s.books[i].id) ? 1 : clamp01(u, 0, .7)));
      setTextOpacity(element, u < 1 ? mix(.15, 1, clamp01(u, 0, .4)) : 1);
    }, onScroll);
  }

  /* giữ thuyền, hoa đăng và độ rõ của từng núi ở đích, để cho hiện dần rồi trả về đúng như cũ */
  function keepExtras(s) {
    const boat = s.activeBoat;
    const lanterns = s.extraLanterns;
    const alphas = { ...s.bookAlpha };
    return (t, bookPart) => {
      s.activeBoat = boat && t < 1 ? { ...boat, alpha: (boat.alpha ?? 1) * t } : boat;
      s.extraLanterns = t < 1 ? lanterns.map(d => ({ ...d, alpha: d.alpha * t })) : lanterns;
      s.bookAlpha = t < 1 ? Object.fromEntries(s.books.map((b, i) => [ i, (alphas[i] ?? 1) * bookPart(i) ])) : alphas;
    };
  }

  /* Cánh cửa: vòng tròn nằm ngang mép nước, nửa trên là vật sáng của trời, nửa dưới là bóng của nó.
     startAt là giây bắt đầu trong cảnh: 0 khi mở app, 1,6 khi vừa đăng nhập xong. */
  function openDoor(startAt, from) {
    const { element } = screen;
    const s = V.state();
    const to = V.takeView();
    const settle = keepExtras(s);
    const radius = from ? from.discRadius : doorRadius(false);
    const shift = from ? from.halfShift : 0;
    const low = from ? from.farAlpha : .55;
    let touched = Boolean(from);
    V.playTransition("enter", OPENING_SECONDS - startAt, u => {
      if (u >= 1) {
        V.blendViews(to, to, 1);
        Object.assign(s, { discFront: 0, halfShift: 0, reveal: 1, propsAlpha: 1, carp: 1 });
        settle(1);
        setTextOpacity(element, 1);
        setTextOpacity(rail(), 1);
        return;
      }
      const t = startAt + u * (OPENING_SECONDS - startAt);
      const apart = easeInOut(clamp01(t, 1.65, 3.05));
      const text = clamp01(t, 2.45, 3.1);
      Object.assign(s.camera, {
        x: to.camera.x, zoom: mix(1, to.camera.zoom, apart), horizon: mix(.5, to.camera.horizon, apart), anchorX: mix(.5, to.camera.anchorX, apart)
      });
      Object.assign(s, {
        discX: mix(.5, to.discX, apart),
        discY: t < .8 ? DROP_HEIGHT * (1 - easeIn(clamp01(t, .08, .8))) : mix(0, to.discY, apart),
        discRadius: t < .8 ? DROP_RADIUS : mix(mix(DROP_RADIUS, radius, easeOut(clamp01(t, .8, 1.5))), to.discRadius, apart),
        discAlpha: 1,
        discFront: 1 - clamp01(t, 1.65, 2.4),
        halfShift: shift * (1 - apart),
        mist: mix(1.5, to.mist, apart),
        farAlpha: mix(from ? low : low * clamp01(t, .7, 1.7), to.farAlpha, apart),
        reveal: clamp01(t, 1.7, 3.4),
        lotus: to.lotus * (from ? 1 : clamp01(t, 1.9, 2.8)),
        propsAlpha: from ? 1 : clamp01(t, 1.8, 2.6),
        storkHeight: to.storkHeight,
        carp: 0
      });
      settle(text, () => clamp01(t, 1.65, 2.3));
      if (!touched && t > .78) {
        touched = true;
        s.addRipple(s.aspect * .5, s.camera.horizon - .012, 1);
        s.addRipple(s.aspect * .5, s.camera.horizon - .012, -1);
      }
      setTextOpacity(element, text);
      setTextOpacity(rail(), text);
    }, onScroll, { blocking: true });
  }

  /* bán kính cánh cửa; lần đầu có hai ô mật khẩu nên cửa to hơn. Đơn vị: bề cao khung hình là 1 */
  function doorRadius(first) {
    const height = window.innerHeight;
    return Math.min(Math.max((first ? .345 : .30) * height, first ? 262 : 222), height * .485, window.innerWidth * .5 - 16) / height;
  }

  /* ---------- cảnh dài che cả màn: mở sách, tạo sách ----------
     Chữ của màn cũ tan đi thì màn sắp tới được nạp luôn, giấu sau cảnh; bấm hay gõ phím là tới thẳng màn ấy. */

  function setPageOpacity(t) {
    for (const el of [ area(), rail() ]) {
      el.style.opacity = t < 1 ? t : "";
    }
  }

  const findHeading = () => document.querySelector("#app-root .page-head h1");

  /* giao tranh cho dải tranh của màn mới; màn ấy chưa có chữ thì chưa giao được */
  function land() {
    if (!findHeading()) {
      return;
    }
    trip.landed = true;
    trip.label.classList.add("is-landed");
    screen = null;
    delete shell().dataset.landscape;
    window.LandscapeStrip.sync();
  }

  function travel(name, seconds, go, begin) {
    if (!V.isShown() || !V.isMoving() || trip) {
      go();
      return;
    }
    V.finishTransitions();
    /* màn đang giữ tranh thôi đặt chữ theo núi; khung tạm này giữ tranh tới lúc giao */
    screen?.onLeave?.();
    screen = { name, element: document.createElement("div"), horizon: V.state().camera.horizon };
    window.LandscapeStrip.yield();
    V.show({ restAfter: seconds });
    pendingHash = null;
    trip = { landed: false, label: document.createElement("div") };
    trip.label.className = "trip-label";
    trip.label.setAttribute("aria-hidden", "true");
    const title = document.createElement("p");
    title.className = "trip-title";
    const skip = document.createElement("p");
    skip.className = "trip-skip";
    skip.textContent = _uiGetMessage("sh_skip").title;
    trip.label.append(title, skip);
    document.body.appendChild(trip.label);
    shell().dataset.landscape = "waiting";
    area().dataset.strip = "full";
    window.scrollTo(0, 0);
    const s = V.state();
    const step = begin(s, title);
    let hasLeft = false;
    const leaveOld = () => {
      if (!hasLeft) {
        hasLeft = true;
        go();
      }
    };
    V.playTransition(name, seconds, u => {
      if (u < 1) {
        const t = u * seconds;
        skip.style.opacity = t > .5 && t < seconds - 1.1 ? .85 : 0;
        if (!trip.landed) {
          setPageOpacity(1 - clamp01(t, 0, FADE_SECONDS));
        }
        if (t > FADE_SECONDS) {
          leaveOld();
        }
        step(t);
      }
    }, () => {
      leaveOld();
      const { landed, label } = trip;
      label.remove();
      Object.assign(s.drum, { alpha: 0, hole: 0, mouth: 0, exit: 0, run: 0 });
      s.propsAlpha = 1;
      s.inkRise = null;
      s.gate = 0;
      s.mist = 1;
      setPageOpacity(1);
      findHeading()?.style.removeProperty("opacity");
      if (!landed) {
        step.settle();
        screen.horizon = s.camera.horizon;
      } else {
        s.mist = .55;
      }
      trip = null;
      window.LandscapeStrip.sync();
    }, { blocking: true });
  }

  /* Mở sách: máy quay lướt sát mặt nước giữa hai vách đá, tới cửa hang ở chân đảo. Mặt trống đồng chắn cửa xoay
     rồi hé ra từ ngôi sao ở giữa; bay xuyên hang thì ra tới vịnh của cuốn sách. Tên sách bay theo, về đúng tên màn mới.
     options: book là id của đảo, title là phần tử tên sách đang hiện, go() chuyển sang màn mới. */
  function openBook({ book, title: source, go }) {
    const i = screen?.name === "shelf" ? V.state().books.findIndex(b => b.id === book) : -1;
    if (i < 0) {
      go();
      return;
    }
    const box = source.getBoundingClientRect();
    const start = { x: box.left, y: box.top, size: parseFloat(getComputedStyle(source).fontSize) };
    const text = source.textContent;
    travel("open_book", OPEN_BOOK_SECONDS, go, (s, title) => {
      const c = s.camera;
      const view = V.takeView();
      const alphas = { ...s.bookAlpha };
      const slot = s.books[i].slot ?? i;
      const f = V.frameSize(railWidth());
      const center = { x: f.aspect / 2, y: .555, r: .335 };
      title.textContent = text;
      const wide = title.offsetWidth || 400;
      const size = Math.min(62, window.innerWidth * .82 / wide * 64);
      const onDrum = { x: window.innerWidth / 2 - wide * size / 128, y: window.innerHeight * .875 - size * .5, size };
      /* tên dài ở Tủ sách xuống hai dòng, tên bay chỉ có một dòng: thu cho vừa cửa sổ */
      start.size = Math.min(start.size, (window.innerWidth - start.x - 20) / wide * 64);
      let last = 0;
      let run = 0;
      const step = t => {
        /* càng tới gần càng nhanh, ra khỏi hang thì chậm lại */
        run += (t - last) * mix(.25, 3.4, clamp01(t, 1.5, 2.6)) * (1 - .75 * clamp01(t, 3, 3.6));
        last = t;
        if (!trip.landed) {
          const near = clamp01(t, 0, 1.75);
          const aside = easeInOut(clamp01(t, 0, 1.15));
          c.zoom = mix(1, 5, near * near * (1.6 - .6 * near));
          c.x = mix(view.camera.x, slot * c.gap, aside);
          c.anchorX = mix(view.camera.anchorX, .5, aside);
          c.horizon = mix(view.camera.horizon, .45, aside);
          c.lift = mix(view.camera.lift, .017, easeInOut(clamp01(t, 0, 1.3)));
          s.gate = clamp01(t, .05, .5);
          s.mist = 1 + .35 * near;
          s.lotus = view.lotus * (1 - clamp01(t, 0, .45));
          s.discAlpha = 1 - .6 * clamp01(t, .3, 1.2);
          s.books.forEach((b, j) => s.bookAlpha[j] = j === i ? 1 : (alphas[j] ?? 1) * (1 - clamp01(t, 0, .8)));
          if (t > 2) {
            land();
          }
        }
        /* dải tranh chỉ vẽ phần đầu trang, còn cảnh này cần cả màn */
        s.coveredPart = 0;
        /* miệng hang mở ra ở chân đảo rồi trùm cả màn */
        const at = trip.landed ? null : V.layer().placeBook(i);
        const come = easeInOut(clamp01(t, .8, 1.85));
        const foot = at ? { x: at.x, y: at.base + .10 * at.height } : center;
        /* màn mới chưa sẵn sàng thì mặt trống còn khép */
        const opening = trip.landed ? t : 0;
        const open = clamp01(opening, 2.05, 2.95);
        Object.assign(s.drum, {
          x: mix(foot.x, center.x, come), y: mix(foot.y, center.y, come),
          r: mix(.02, center.r, come) * (1 + .25 * clamp01(t, 1.85, 2.8)),
          alpha: clamp01(t, .8, .95), mouth: mix(.03, .56, come) + easeIn(clamp01(t, 1.45, 2)) * 2.6,
          spin: 1.2 * clamp01(t, .8, 3.3) + 3.2 * easeInOut(clamp01(t, 1, 3)),
          hole: easeIn(open) * 6 + .5 * easeOut(clamp01(opening, 2.05, 2.5)),
          exit: opening ? .035 * clamp01(opening, 2.05, 2.3) + Math.pow(clamp01(opening, 2.15, 3.5), 3.2) * 2.9 : 0,
          run, lamp: 1
        });
        s.propsAlpha = trip.landed ? clamp01(t, 2.9, 3.4) : 1 - clamp01(t, .5, 1);
        if (trip.landed) {
          /* hai vách đá giạt ra, nhường chỗ cho chữ */
          s.gate = 1 - clamp01(t, 2.85, 3.4);
          /* hiện rất mờ trước để máy vẽ sẵn chữ */
          setPageOpacity(Math.max(.004, clamp01(t, 3.15, 3.7)));
        }
        /* tên sách */
        const rise = easeInOut(clamp01(t, .2, 1.6));
        const spot = { x: mix(start.x, onDrum.x, rise), y: mix(start.y, onDrum.y, rise), size: mix(start.size, onDrum.size, rise) };
        let alpha = clamp01(t, 0, .15);
        const heading = trip.landed ? findHeading() : null;
        if (heading) {
          const end = heading.getBoundingClientRect();
          const endSize = parseFloat(getComputedStyle(heading).fontSize);
          const fall = easeInOut(clamp01(t, 2.75, 3.6));
          spot.x = mix(spot.x, end.left, fall);
          spot.y = mix(spot.y, end.top + (end.height - endSize * 1.1) / 2, fall);
          spot.size = mix(spot.size, endSize, fall);
          /* tên một dòng thì bay tới đúng chỗ rồi thay bằng tên thật; tên nhiều dòng thì mờ dần sang */
          const isLong = end.height > endSize * 1.9;
          heading.style.opacity = isLong ? clamp01(t, 3.4, 3.75) : 0;
          alpha = isLong ? 1 - clamp01(t, 3.2, 3.5) : 1;
        } else if (t > 2.8) {
          alpha = 1 - clamp01(t, 3.3, 3.7);
        }
        title.style.transform = `translate(${spot.x}px, ${spot.y}px) scale(${spot.size / 64})`;
        title.style.opacity = alpha;
        title.classList.toggle("is-on-drum", t > 1.3 && t < 2.9);
      };
      /* màn mới nạp chậm hơn cả cảnh thì tranh về lại góc nhìn cũ, chờ màn ấy */
      step.settle = () => {
        Object.assign(c, view.camera);
        s.bookAlpha = {};
        s.lotus = view.lotus;
        s.discAlpha = 1;
      };
      return step;
    });
  }

  /* Mốc tạo sách: máy quay lùi ra, lướt tới khoảng sương trống, hòn núi của cuốn mới lên mực từ
     mặt nước. options: mountain là núi mới, others là các núi đứng sau nó, title, go() */
  function raiseBook({ mountain, others, title: text, go }) {
    travel("raise_book", RAISE_BOOK_SECONDS, go, (s, title) => {
      const from = V.takeView();
      const f = V.frameSize(railWidth());
      const books = [ mountain, ...others.filter(b => b.id !== mountain.id) ];
      reset(s);
      s.setBooks(books);
      s.camera = V.shelfCamera(0, railWidth());
      Object.assign(s, { discX: s.camera.anchorX + f.gap / 2 / f.aspect, discRadius: f.aspect < 1.15 ? .052 : .064, discY: Math.min(.235, f.horizon - .16) });
      s.inkRise = { i: 0, u: 0, oldTile: null, strength: 2.6 };
      const to = V.takeView();
      title.textContent = text;
      title.classList.add("is-on-sky");
      title.style.maxWidth = `${Math.round((f.gap - 2 * s.discRadius) * f.height) - 12}px`;
      let touched = false;
      const step = t => {
        V.blendViews(from, to, easeInOut(clamp01(t, 0, 1.5)));
        s.inkRise.u = clamp01(t, 1.2, 3.4);
        s.inkRise.strength = 1 + 1.6 * (1 - easeInOut(clamp01(t, 3.4, 4.6)));
        s.mist = 1 + 1.1 * Math.sin(Math.PI * clamp01(t, .4, 3.4));
        books.forEach((b, j) => s.bookAlpha[j] = j ? clamp01(t, .3, 1.5) : 1);
        const at = V.layer().placeBook(0);
        if (!touched && t > 1.1) {
          touched = true;
          s.addRipple(at.x, at.base - .02, 1);
        }
        title.style.transform = `translate(${at.x * f.height}px, ${(1 - at.top) * f.height - 16}px) translate(-50%, -100%)`;
        title.style.opacity = clamp01(t, 2.8, 3.7);
      };
      step.settle = () => {
        V.blendViews(to, to, 1);
        s.bookAlpha = {};
      };
      return step;
    });
  }

  window.LandscapeFull = {
    prepare,
    openBook,
    raiseBook,
    holds,
    open,
    replace,
    refresh,
    cancel,
    release,
    doorRadius,
    easeIn,
    easeOut,
    DROP_RADIUS,
    DROP_HEIGHT,
    name: () => screen?.name ?? null
  };
})();

/* ==========================================================================
   Đứng trước cánh cửa: màn Đăng nhập (login.js gọi)
     show(element, kind)   kind: "first" tạo mật khẩu, "login", "locked" tạm khóa, "waiting" chờ máy chủ
     shake()               sai mật khẩu, hai nửa lệch nhau rồi khép lại
     setMismatch(on)       hai ô mật khẩu chưa khớp thì hai nửa còn lệch
     ripple(input)         mỗi chữ gõ vào làm mặt nước gợn một vòng nhỏ
   ========================================================================== */
(function() {
  "use strict";

  const V = window.LandscapeView;
  const Full = window.LandscapeFull;
  const { clamp01, mix } = V;

  const DROP_LOOP_SECONDS = 1.9;
  const BLOOM_SECONDS = 1;
  const MISMATCH_SHIFT = .030;
  const RESIZE_SECONDS = .4;
  /* khoảng cách (px) từ chữ tới mép cánh cửa; sát mép thì cửa sẫm lại, chữ khó đọc */
  const EDGE_ROOM = 26;

  let kind = "";
  let mismatched = false;
  let lastRipple = 0;
  let radius = 0;
  let watcher = null;

  /* nửa dưới có thêm chữ (cách đặt lại mật khẩu, lời báo lỗi) thì cánh cửa nở ra cho vừa chữ */
  function fitRadius(element) {
    const base = Full.doorRadius(kind === "first");
    if (kind !== "first" && kind !== "login") {
      return base;
    }
    const height = window.innerHeight;
    const middle = window.innerWidth / 2;
    const words = document.createTreeWalker(element.querySelector(".lg-low"), NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    let reach = 0;
    while (words.nextNode()) {
      range.selectNodeContents(words.currentNode);
      for (const box of range.getClientRects()) {
        reach = Math.max(reach, Math.hypot(Math.max(middle - box.left, box.right - middle), box.bottom - height / 2));
      }
    }
    return Math.max(base, Math.min(reach + EDGE_ROOM, height * .485, middle - 16) / height);
  }

  function refit(element) {
    if (Full.name() !== "login" || !element.isConnected) {
      return;
    }
    const to = fitRadius(element);
    if (Math.abs(to - radius) < .002) {
      return;
    }
    const s = V.state();
    const from = radius;
    radius = to;
    V.playTransition("door_size", RESIZE_SECONDS, u => {
      s.discRadius = mix(from, to, Full.easeOut(u));
    });
  }

  function place(s, f, element) {
    const isWaiting = kind === "waiting";
    radius = fitRadius(element);
    s.setBooks([]);
    s.camera = { x: 0, zoom: 1, horizon: .5, anchorX: .5, mountainHeight: f.mountainHeight, gap: f.gap };
    Object.assign(s, {
      discX: .5, discY: isWaiting && V.isMoving() ? Full.DROP_HEIGHT : 0, discRadius: isWaiting ? V.isMoving() ? Full.DROP_RADIUS : .03 : radius,
      discAlpha: kind === "locked" ? .12 : 1, discFront: 1, carp: 0, mist: 1.5, farAlpha: .55, storkHeight: f.height < 700 ? .31 : .40,
      halfShift: mismatched ? MISMATCH_SHIFT : 0,
      activeBoat: { x: Math.min(f.aspect - .12, f.aspect * .5 + radius + .20), y: .056, h: .080, alpha: 1 }
    });
  }

  function show(element, nextKind) {
    const wasWaiting = kind === "waiting" && Full.name() === "login";
    const dropFrom = wasWaiting ? V.state().discY : 0;
    kind = nextKind;
    mismatched = false;
    if (Full.name() === "login") {
      V.dropTransition("door");
      Full.replace(element);
    } else {
      Full.open(element, { name: "login", place, restAfter: 6, onLeave });
    }
    watcher?.disconnect();
    watcher = new ResizeObserver(() => refit(element));
    watcher.observe(element.querySelector(".lg-low"));
    if (kind === "waiting") {
      if (V.isMoving()) {
        fall();
      }
    } else if (wasWaiting) {
      bloom(element, dropFrom);
    }
  }

  function onLeave() {
    watcher?.disconnect();
    kind = "";
    mismatched = false;
  }

  /* đang chờ app: giọt mực rơi, gặp bóng, gợn một vòng, rồi lại rơi */
  function fall() {
    const s = V.state();
    let touched = false;
    V.playTransition("door", DROP_LOOP_SECONDS, u => {
      const v = clamp01(u, 0, .52);
      s.discY = Full.DROP_HEIGHT * (1 - Full.easeIn(v));
      s.discAlpha = v < 1 ? 1 : 1 - clamp01(u, .52, .66);
      if (v >= 1 && !touched && u < 1) {
        touched = true;
        s.addRipple(s.aspect * .5, s.camera.horizon - .012, -1);
      }
    }, () => {
      if (kind !== "waiting") {
        return;
      }
      if (V.isMoving()) {
        fall();
      } else {
        Object.assign(s, { discY: 0, discRadius: .03, discAlpha: 1 });
      }
    });
  }

  /* máy chủ trả lời: giọt mực đang rơi thì nở thành cánh cửa */
  function bloom(element, dropFrom) {
    const s = V.state();
    const radius = s.discRadius;
    const form = element.querySelector(".lg-box");
    V.playTransition("door", BLOOM_SECONDS, u => {
      s.discY = dropFrom * (1 - Full.easeIn(clamp01(u, 0, .4)));
      s.discRadius = mix(Full.DROP_RADIUS, radius, Full.easeOut(clamp01(u, .4, 1)));
      form.style.opacity = u < 1 ? clamp01(u, .75, 1) : "";
    });
  }

  function shake() {
    if (Full.name() !== "login") {
      return;
    }
    const s = V.state();
    V.playTransition("door", .8, u => {
      s.halfShift = u < 1 ? .045 * Math.sin(u * Math.PI * 5) * (1 - u) : 0;
    });
  }

  function setMismatch(on) {
    if (Full.name() !== "login" || on === mismatched) {
      return;
    }
    const s = V.state();
    const from = s.halfShift;
    const to = on ? MISMATCH_SHIFT : 0;
    mismatched = on;
    V.playTransition("door", .5, u => {
      s.halfShift = mix(from, to, Full.easeOut(u));
    }, () => {
      if (!on && V.isMoving()) {
        s.addRipple(s.aspect * .5, s.camera.horizon - .012, -1);
      }
    });
  }

  function ripple(input) {
    const now = performance.now();
    if (Full.name() !== "login" || !V.isMoving() || now - lastRipple < 160) {
      return;
    }
    lastRipple = now;
    const s = V.state();
    const x = input.getBoundingClientRect().left + 16 + Math.min(24, input.value.length) * 9;
    V.wake();
    s.addRipple(x / window.innerHeight, s.camera.horizon - .014, -.32);
  }

  window.LandscapeDoor = { show, shake, setMismatch, ripple };
})();
