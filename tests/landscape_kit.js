/* Trang kiểm tranh Non nước: vẽ đủ các hình ở DESIGN.md §5 bằng mã thật của app.
   Ba hình đi liền với chữ nằm ở nhiệm vụ khác: dòng sông (8c.2), khuyên son (8c.7), trăng cạnh ngày truyện (8c.10). */
(function () {
  "use strict";
  const V = window.LandscapeView;
  const { clamp01, mix, easeInOut } = V;
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const root = document.documentElement;

  /* sách giả, cùng số liệu với trang mẫu để so được từng hòn núi */
  const makeBooks = () => [
    { id: "a", seed: 71, chapterCount: 8, plannedCount: 12, actCount: 2, pending: "waiting", offset: .012 },
    { id: "b", seed: 1690, chapterCount: 182, plannedCount: 300, actCount: 6, pending: "error", offset: 0 },
    { id: "c", seed: 9, chapterCount: 0, plannedCount: 2, actCount: 0, pending: "", offset: .020 },
  ];

  /* ---------- đặt tranh ---------- */
  function reset(books = makeBooks()) {
    const s = V.state();
    s.setBooks(books);
    Object.assign(s, {
      camera: V.shelfCamera(V.frameSize().gap), reveal: 1, mist: 1, bookAlpha: {}, propsAlpha: 1, waterSpeed: 1,
      coveredPart: 0, storkHeight: .47, activeBoat: null, extraLanterns: [], hideBookLanterns: false, inkRise: null,
      discFront: 0, halfShift: 0, discX: .8, discY: .235, discRadius: .064, discAlpha: 1, farAlpha: 1, lotus: 1, carp: 1,
      drum: { x: 0, y: 0, r: .1, hole: 0, alpha: 0, spin: 0, mouth: 0, exit: 0, run: 0, lamp: 1 },
    });
    return s;
  }
  /* đứng trước một cuốn; mặt trời và mặt trăng đứng bên trái chân núi */
  function nearBook(i, books) {
    const s = reset(books);
    s.camera = V.bookCamera(i, .44);
    Object.assign(s, { discX: .42, discY: .063, discRadius: .058, lotus: 0, farAlpha: .62 });
    s.bookAlpha = Object.fromEntries(s.books.map((b, k) => [k, k === i ? 1 : 0]));
    return s;
  }
  function gate(halfShift = 0) {
    const s = reset();
    const f = V.frameSize();
    s.camera = { ...V.shelfCamera(0), horizon: .5, anchorX: .5 };
    Object.assign(s, { discX: .5, discY: 0, discRadius: .3, discFront: 1, halfShift, mist: 1.5, farAlpha: .55, storkHeight: .4, carp: 0 });
    s.bookAlpha = { 0: 0, 1: 0, 2: 0 };
    s.activeBoat = { x: f.aspect * .5 + .5, y: .056, h: .080, alpha: 1 };
    return s;
  }

  const VIEWS = {
    shelf: ["Tủ sách", "Hòn núi là cuốn sách, mỗi ngọn là một hồi. Cuốn bên phải còn là nét phác. Hoa đăng là việc đang chờ. Nửa ngày có cò và cá chép, nửa đêm có đom đóm và đình lên đèn.", () => reset()],
    setup: ["Sách đang thiết lập", "Mực lên dần theo số phần đã xong: 0, 3 và 6 phần.", () => reset([0, 3, 6].map((n, i) => ({ id: "t" + n, seed: 40 + i, chapterCount: 0, plannedCount: 1, actCount: 0, setupDone: n, pending: "", offset: .01 })))],
    near: ["Một cuốn sách", "Ngọn nét phác là hồi chưa viết. Mặt trời đứng sát mép nước.", () => nearBook(0)],
    long: ["Sách 182 chương", "Nhiều ngọn, có tháp, đa và hai mái đình.", () => nearBook(1)],
    boat: ["Thuyền và hoa đăng", "Thuyền là chỗ đang đứng. Mỗi cảnh viết xong thả một hoa đăng.", () => {
      const s = nearBook(0);
      s.hideBookLanterns = true;
      s.activeBoat = { x: s.aspect * .62, y: .12, h: .13, alpha: 1 };
      s.extraLanterns = [.30, .40, .50].map((x, i) => ({ x: s.aspect * x, y: .10 + .02 * i, h: .06, alpha: 1 }));
    }],
    sun_high: ["Đầu chặng", "Mặt trời còn cao: mới vào chặng.", () => { nearBook(0).discY = .34; }],
    sun_low: ["Giữa chặng", "Mặt trời xuống dần: đi được nửa chặng.", () => { nearBook(0).discY = .19; }],
    sun_touch: ["Xong chặng", "Mặt trời chạm bóng của nó: xong chặng, đã lưu đủ hoặc không còn việc.", () => { nearBook(0).discY = .060; }],
    gate: ["Cánh cửa", "Vòng tròn nửa mặt trời, nửa mặt trăng: cửa vào app.", () => gate()],
    gate_wrong: ["Cửa lệch", "Hai nửa lệch nhau: mật khẩu sai hoặc hai ô chưa khớp.", () => gate(.045)],
    ink_drop: ["Giọt mực", "Giọt mực rơi gặp bóng của nó: đang mở app hoặc đang chờ máy chủ.", () => Object.assign(gate(), { discRadius: .0085, discY: .25, discFront: 0 })],
    broken_run: ["Sương dày", "Sương dày, nước lặng: việc đang chạy bị đứt giữa chừng.", () => Object.assign(nearBook(0), { mist: 2.6, waterSpeed: .16 })],
    drum: ["Vành trống đồng", "Chỉ hiện trong chuyển cảnh: một mốc vừa xong, đang mở sách, đang mở app.", () => {
      const s = reset();
      s.drum = { x: s.aspect / 2, y: .555, r: .355, hole: 0, alpha: 1, spin: .6, mouth: 3, exit: 0, run: 0, lamp: 1 };
    }],
  };
  let current = "shelf";
  function setView(name) {
    V.finishTransitions();
    current = name;
    VIEWS[name][2]();
    $("meaning").textContent = VIEWS[name][1];
    document.querySelectorAll("#views button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.name === name)));
    V.wake();
  }

  /* ---------- cảnh động ---------- */
  const finished = [];
  const ended = (name) => () => { finished.push(name); drawPapers(); };
  const SCENES = {
    move: ["Sang màn khác (1,1 giây)", () => {
      setView("shelf");
      const s = V.state();
      const from = V.takeView();
      nearBook(0);
      const to = V.takeView();
      V.playTransition("move", 1.1, (u) => { V.blendViews(from, to, easeInOut(u)); s.lotus = 1 - easeInOut(u); }, ended("move"));
    }],
    open_book: ["Mở sách (3,3 giây)", () => {
      setView("shelf");
      const s = V.state();
      const from = V.takeView();
      const disc = { x: s.aspect * s.discX, y: s.camera.horizon - s.discY, r: s.discRadius };
      const center = { x: s.aspect / 2, y: .555, r: .355 };
      let inside = false;
      const enter = () => { inside = true; nearBook(0); };
      const place = V.layer().placeBook(0);
      s.addRipple(place.x, place.base - .02, 1);
      V.playTransition("open_book", 3.3, (u) => {
        const t = u * 3.3;
        if (!inside && t > 2.2) enter();
        if (!inside) {
          const z = easeInOut(clamp01(t, 0, 1.75));
          s.camera.zoom = mix(from.camera.zoom, 1.75, z);
          s.camera.x = mix(from.camera.x, 0, easeInOut(clamp01(t, 0, 1)));
          s.camera.horizon = mix(from.camera.horizon, 1.42, easeInOut(clamp01(t, .62, 1.95)));
          s.mist = 1 + .5 * z;
          s.lotus = 1 - clamp01(t, 0, .6);
        }
        const g = easeInOut(clamp01(t, .75, 1.85));
        const out = Math.pow(clamp01(t, 2.25, 3.3), 3);
        s.drum = {
          x: mix(disc.x, center.x, g), y: mix(disc.y, center.y, g), r: mix(disc.r, center.r, g) + out * 2.3,
          alpha: u < 1 ? clamp01(t, .24, .74) : 0, mouth: 3 * easeInOut(clamp01(t, 1, 1.85)), run: t * .5, lamp: 1,
          spin: 1.2 * clamp01(t, .7, 3.3) + 2.6 * easeInOut(clamp01(t, .9, 3.2)), hole: u < 1 ? 1.25 * clamp01(t, 2.3, 3.3) : 0, exit: 2.6 * Math.pow(clamp01(t, 2.4, 3.3), 3),
        };
        s.propsAlpha = inside ? clamp01(t, 2.6, 3.1) : 1 - clamp01(t, .7, 1.2);
      }, ended("open_book"), { blocking: true });
    }],
    act_closed: ["Khép hồi (7 giây)", () => {
      const s = nearBook(0);
      V.layer().getTile(s.books[0]) || V.requestDraw();
      Object.assign(s.books[0], { actCount: 3, chapterCount: 12, pending: "" });
      const drawer = V.layer();
      const oldTile = drawer.replaceTile(s.books[0]);
      s.inkRise = { i: 0, u: 0, oldTile, strength: 1 };
      const top = s.discY + .34;
      const ripple = [.9, 2.4];
      V.playTransition("act_closed", 7, (u) => {
        const t = u * 7;
        s.inkRise.u = clamp01(t, 1.2, 4);
        s.discY = u < 1 ? mix(top, s.discRadius + .004, easeInOut(clamp01(t, 1.6, 4.4))) : s.discRadius + .004;
        if (ripple.length && t > ripple[0] && u < 1) {
          ripple.shift();
          const p = V.layer().placeBook(0);
          s.addRipple(p.x, p.base - .02, 1);
        }
      }, () => {
        s.inkRise = null;
        if (oldTile) drawer.deleteTile(oldTile);
        ended("act_closed")();
      }, { blocking: true });
    }],
    app_open: ["Mở app (3,5 giây)", () => {
      reset();
      const to = V.takeView();
      const s = gate();
      s.discFront = 1;
      let dropped = false;
      V.playTransition("app_open", 3.5, (u) => {
        const t = u * 3.5;
        const e = easeInOut(clamp01(t, 1.65, 3.05));
        const grow = 1 - Math.pow(1 - clamp01(t, .8, 1.5), 3);
        s.camera.horizon = mix(.5, to.camera.horizon, e);
        s.camera.x = to.camera.x;
        s.camera.anchorX = mix(.5, to.camera.anchorX, e);
        s.discX = mix(.5, to.discX, e);
        s.discY = t < .8 ? .47 * (1 - Math.pow(clamp01(t, .08, .8), 3)) : mix(0, to.discY, e);
        s.discRadius = t < .8 ? .0085 : mix(mix(.0085, .3, grow), to.discRadius, e);
        s.discFront = 1 - clamp01(t, 1.65, 2.4);
        s.mist = 1.5 - .5 * e;
        s.reveal = clamp01(t, 1.7, 3.4);
        [0, 1, 2].forEach((i) => { s.bookAlpha[i] = clamp01(t, 1.65, 2.3); });
        s.activeBoat = null;
        s.propsAlpha = clamp01(t, 1.8, 2.6);
        s.farAlpha = mix(.55, 1, e);
        if (!dropped && t > .78 && u < 1) { dropped = true; s.addRipple(s.aspect / 2, s.camera.horizon - .012, 1); }
      }, () => { s.carp = 1; ended("app_open")(); }, { blocking: true });
    }],
    new_book: ["Tạo sách (4,6 giây)", () => {
      const s = reset([...makeBooks(), { id: "new", seed: 1311, chapterCount: 0, plannedCount: 1, actCount: 0, pending: "", offset: .01 }]);
      const x0 = s.camera.x;
      V.layer().replaceTile(s.books[3]);
      s.inkRise = { i: 3, u: 0, oldTile: null, strength: 2.6 };
      V.playTransition("new_book", 4.6, (u) => {
        const t = u * 4.6;
        s.camera.x = mix(x0, 2.4 * s.camera.gap, easeInOut(clamp01(t, 0, 1.5)));
        s.inkRise.u = clamp01(t, 1.2, 3.4);
        s.inkRise.strength = 1 + 1.6 * (1 - easeInOut(clamp01(t, 3.4, 4.6)));
        s.mist = 1 + 1.1 * Math.sin(Math.PI * clamp01(t, .4, 3.4));
      }, () => { s.inkRise = null; ended("new_book")(); }, { blocking: true });
    }],
    gate_shake: ["Mật khẩu sai (0,8 giây)", () => {
      setView("gate");
      const s = V.state();
      V.playTransition("gate_shake", .8, (u) => { s.halfShift = u < 1 ? .045 * Math.sin(u * Math.PI * 5) * (1 - u) : 0; }, ended("gate_shake"));
    }],
  };

  /* ---------- tình huống ---------- */
  let lossExtension = null;
  const CASES = {
    theme: ["Đổi nền", () => { root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark"; drawPapers(); }],
    motion: ["Bật tắt hiệu ứng", () => { root.dataset.motion = root.dataset.motion === "off" ? "on" : "off"; }],
    lose: ["Ngắt card đồ họa", () => { lossExtension ??= V.state().gl?.getExtension("WEBGL_lose_context"); lossExtension?.loseContext(); }],
    restore: ["Trả card đồ họa", () => { lossExtension?.restoreContext(); }],
    draw_error: ["Hỏng lúc đang vẽ", () => { V.state().draw = () => { throw new Error("lỗi thử"); }; V.requestDraw(); }],
    hide: ["Cất tranh", () => V.hide()],
    show: ["Hiện tranh", () => { V.show(showOptions); }],
    cover: ["Giấy che hết", () => { const s = V.state(); s.coveredPart = s.coveredPart ? 0 : 1; V.requestDraw(); }],
  };

  /* ---------- hình nhỏ đặt trên giấy ---------- */
  function drawPapers() {
    const night = root.dataset.theme === "dark";
    const P = window.LandscapeProps;
    const items = [];
    const books = V.state().books;
    if (books[0]?.actCount) {
      for (let act = 1; act <= books[0].actCount; act++) items.push([V.layer().drawActPortrait(books[0], act, night), "Hồi " + act]);
    }
    items.push([P.propImageUrl("lantern", night, 144), "Hoa đăng"], [P.propImageUrl("hall", night, 144), "Đình"]);
    for (const name of ["hall", "bamboo", "carp0", "stork3", "lotus"]) items.push([P.sketchImageUrl(name, night, 144), "Nét phác"]);
    for (const inked of [0, .4, .8, 1]) items.push([P.sketchImageUrl("boat", night, 144, inked), "Mực lên " + inked * 100 + "%"]);
    $("papers").replaceChildren(...items.filter(([url]) => url).map(([url, label]) => {
      const figure = document.createElement("figure");
      const img = document.createElement("img");
      const caption = document.createElement("figcaption");
      img.src = url;
      img.alt = "";
      caption.textContent = label;
      figure.append(img, caption);
      return figure;
    }));
  }

  /* ---------- bảng điều khiển và bộ đếm ---------- */
  function addButtons(host, table, run) {
    Object.entries(table).forEach(([name, entry]) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = entry[0];
      b.dataset.name = name;
      b.addEventListener("click", () => run(name));
      $(host).append(b);
    });
  }
  addButtons("views", VIEWS, setView);
  addButtons("scenes", SCENES, (name) => { V.finishTransitions(); SCENES[name][1](); });
  addButtons("cases", CASES, (name) => CASES[name][1]());

  let lastCount = 0;
  setInterval(() => {
    const count = V.drawCount();
    $("status").textContent = `Lớp vẽ: ${V.usesStill() ? "tranh tĩnh" : "tranh thật"}${V.isResting() ? ", đang nghỉ" : ""}\nVẽ trong giây qua: ${count - lastCount}, tổng: ${count}\nCảnh đã chạy xong: ${finished.length}`;
    lastCount = count;
  }, 1000);

  const showOptions = { restAfter: Number(params.get("rest") || 4) };
  if (params.get("gl") === "broken") {
    /* giả lập máy biên dịch hình bị hỏng */
    const compile = WebGL2RenderingContext.prototype.shaderSource;
    WebGL2RenderingContext.prototype.shaderSource = function (shader, source) {
      return compile.call(this, shader, source.includes("uScene") ? source + "\nhỏng" : source);
    };
  }
  V.show(showOptions);
  setView(params.get("view") || "shelf");
  setTimeout(drawPapers, 600);
  if (params.get("panel") === "off") {
    $("panel").hidden = $("papers").hidden = true;
  }
  window.LandscapeKit = { VIEWS, SCENES, CASES, setView, finished, drawPapers };
})();
