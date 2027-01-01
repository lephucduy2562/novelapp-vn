/* ==========================================================================
   landscape_still.js — Tranh "Non nước": lớp vẽ tĩnh bằng canvas thường
   Dùng cho máy không có WebGL và lúc card đồ họa bị ngắt giữa chừng. Đứng yên,
   không có hoạt ảnh. Dùng đúng các khối đá và cách bày vịnh của LandscapePainter,
   nhưng tô từng khối thành một tấm hình bằng JavaScript rồi xếp các tấm hình lên;
   tô từng ít hàng một để trang không đứng, khối nào gần thì hiện trước.
   Có source thì đọc trạng thái của lớp kia, dùng khi đứng thay giữa chừng.
   ========================================================================== */
(function() {
  "use strict";
  const { buildRock, rockFaces } = window.LandscapeMountain;
  const V = window.LandscapeProps;
  const Painter = window.LandscapePainter;
  const TAU = Math.PI * 2;
  const clamp = (x, a, b) => x < a ? a : x > b ? b : x;
  const smooth = (a, b, x) => {
    const t = clamp((x - a) / (b - a), 0, 1);
    return t * t * (3 - 2 * t);
  };
  const mix = (a, b, t) => a + (b - a) * t;
  const blend = (a, b, t) => [ mix(a[0], b[0], t), mix(a[1], b[1], t), mix(a[2], b[2], t) ];
  const css = (c, alpha = 1) => `rgba(${c.map(v => Math.round(clamp(v, 0, 1) * 255)).join()},${alpha})`;
  const hash = (x, y) => {
    let h = Math.imul(Math.floor(x), 1597334677) ^ Math.imul(Math.floor(y), 3812015801 | 0);
    h = Math.imul(h ^ h >>> 15, 0x846ca68b);
    return ((h ^ h >>> 16) >>> 0) / 4294967295;
  };
  const valueNoise = (x, y) => {
    const i = Math.floor(x);
    const j = Math.floor(y);
    const f = smooth(0, 1, x - i);
    return mix(mix(hash(i, j), hash(i + 1, j), f), mix(hash(i, j + 1), hash(i + 1, j + 1), f), smooth(0, 1, y - j));
  };
  const makeCanvas = (w, h) => {
    const c = document.createElement("canvas");
    c.width = w;
    c.height = h;
    return [ c, c.getContext("2d") ];
  };

  /* ---------- tô một khối đá thành hình ---------- */

  const GOLD = [ .905, .655, .270 ];
  const LIGHT = [ -.62, .56, -.55 ];
  const shapes = [];
  let faces = null;

  /* màu của một điểm trên vách: ban ngày, ban đêm, độ rõ. Cùng cách pha với ROCK_FRAGMENT */
  function paintPoint(n, skin, t, hollow, sketch, seed) {
    const a1 = valueNoise(skin * 9 + seed, t * 3 + seed);
    const a2 = valueNoise(skin * 31 + seed, t * 9);
    const a3 = valueNoise(skin * 70, t * 44 + seed);
    /* nét bút dọc vách, mực đậm ở đỉnh rồi cạn dần xuống chân */
    const key = smooth(.34, .82, (n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2]) * .5 + .5 + (a1 - .5) * .3);
    const wash = smooth(-.02, .85, t + (a1 - .5) * .34);
    const rim = 1 - Math.abs(n[2]);
    const dry = smooth(.25, .65, a3 * .6 + a2 * .4);
    const crack = smooth(.46, .22, hollow + (a2 - .5) * .24);
    const strokes = smooth(.13, .02, Math.abs(valueNoise(skin * 24 + a1 * 1.2 + seed, t * 4) - .5)) * dry * mix(.4, 1, smooth(.75, .25, key));
    const outline = smooth(.72, .97, rim + (a3 - .5) * .3) * dry;
    if (sketch) {
      const pen = clamp(Math.max(smooth(.70, .92, rim + (a3 - .5) * .4), strokes * .9, crack * .5), 0, 1);
      return [ blend([ .95, .94, .905 ], [ .07, .17, .235 ], pen), blend([ .06, .125, .14 ], GOLD, pen), Math.max(pen * .9, .30 + .40 * smooth(.05, .75, t)) ];
    }
    const leaf = smooth(.16, .52, n[1] + (a1 - .5) * .9 + .16 * smooth(.5, 1, t)) * smooth(.02, .09, t);
    const dots = leaf * smooth(.56, .70, a3);
    const ink = .06 + wash * (.22 + 1.18 * (1 - key)) * (.62 + .76 * a2) + (strokes * 1.05 + crack * .6) * mix(.25, 1, wash) + outline * .5 * mix(.35, 1, wash) + dots * .8;
    let day = [ .945 * Math.exp(-ink * 1.52), .935 * Math.exp(-ink * 1.24), .895 * Math.exp(-ink * 1.12) ];
    day = blend(day, [ day[0] * .74, day[1] * .97, day[2] * .86 ], leaf * .62);
    day = blend(day, [ day[0] * 1.03, day[1] * .93, day[2] * .82 ], smooth(.40, .05, t) * .55);
    let night = blend([ .030, .078, .096 ], [ .170, .300, .315 ], key * (.55 + .45 * a2) * mix(.55, 1, wash));
    night = blend(night, blend([ .50, .31, .12 ], GOLD, key), clamp(strokes * (.52 + .48 * key) + outline * .7 + dots * .4, 0, 1) * mix(.25, 1, wash));
    return [ day, night, 1 ];
  }

  /* từng ít mặt một, mỗi chặng nghỉ một nhịp. Trả về {left, width, height, day, night, haze}: hình và chỗ đứng tính theo bề cao khối đá */
  function* bakeRock({ shape, ratio, depth, turn, sketch, seed }, H) {
    shapes[shape] ??= buildRock(shape);
    faces ??= rockFaces(2);
    yield;
    const data = shapes[shape];
    const count = data.length / 8;
    const cos = Math.cos(turn);
    const sin = Math.sin(turn);
    const P = new Float32Array(count * 10);
    let left = 9;
    let right = -9;
    let height = 0;
    for (let i = 0; i < count; i++) {
      const [x, y, z, nx, ny, nz, skin, hollow] = data.subarray(i * 8, i * 8 + 8);
      const px = x * ratio * cos - z * depth * sin;
      const n = [ nx / ratio * cos - nz / depth * sin, ny, nx / ratio * sin + nz / depth * cos ];
      const l = Math.hypot(...n) || 1;
      const [day, night, alpha] = paintPoint(n.map(v => v / l), skin, y, hollow, sketch, seed);
      P.set([ px, y, x * ratio * sin + z * depth * cos, ...day, ...night, alpha ], i * 10);
      left = Math.min(left, px);
      right = Math.max(right, px);
      height = Math.max(height, y);
      if (i % 2500 === 2499) {
        yield;
      }
    }
    const W = Math.max(4, Math.ceil((right - left) * H) + 2);
    const T = Math.max(4, Math.ceil(height * H) + 1);
    const near = new Float32Array(W * T).fill(9);
    const pictures = [ new Uint8ClampedArray(W * T * 4), new Uint8ClampedArray(W * T * 4), new Uint8ClampedArray(W * T * 4) ];
    for (let f = 0; f < faces.length; f += 3) {
      if (f % 3600 === 3597) {
        yield;
      }
      const [a, b, c] = [ faces[f] * 10, faces[f + 1] * 10, faces[f + 2] * 10 ];
      const ax = (P[a] - left) * H;
      const ay = T - P[a + 1] * H;
      const bx = (P[b] - left) * H;
      const by = T - P[b + 1] * H;
      const cx = (P[c] - left) * H;
      const cy = T - P[c + 1] * H;
      const area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay);
      if (Math.abs(area) < 1e-6) {
        continue;
      }
      const y1 = Math.min(T - 1, Math.ceil(Math.max(ay, by, cy)));
      const x1 = Math.min(W - 1, Math.ceil(Math.max(ax, bx, cx)));
      for (let y = Math.max(0, Math.floor(Math.min(ay, by, cy))); y <= y1; y++) {
        for (let x = Math.max(0, Math.floor(Math.min(ax, bx, cx))); x <= x1; x++) {
          const v = ((x - ax) * (cy - ay) - (cx - ax) * (y - ay)) / area;
          const w = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / area;
          const u = 1 - v - w;
          const k = y * W + x;
          const z = u * P[a + 2] + v * P[b + 2] + w * P[c + 2];
          if (u < -.02 || v < -.02 || w < -.02 || z >= near[k]) {
            continue;
          }
          near[k] = z;
          const alpha = 255 * (u * P[a + 9] + v * P[b + 9] + w * P[c + 9]);
          for (let m = 0; m < 3; m++) {
            pictures[0][k * 4 + m] = 255 * (u * P[a + 3 + m] + v * P[b + 3 + m] + w * P[c + 3 + m]);
            pictures[1][k * 4 + m] = 255 * (u * P[a + 6 + m] + v * P[b + 6 + m] + w * P[c + 6 + m]);
          }
          pictures[0][k * 4 + 3] = pictures[1][k * 4 + 3] = pictures[2][k * 4 + 3] = alpha;
        }
      }
    }
    const [day, night, outline] = pictures.map(d => {
      const [c, g] = makeCanvas(W, T);
      g.putImageData(new ImageData(d, W, T), 0, 0);
      return c;
    });
    /* bóng của khối đá mang màu sương: núi càng xa càng tan vào màu này */
    const haze = [ HAZE_DAY, HAZE_NIGHT ].map(([low, high]) => {
      const [c, g] = makeCanvas(W, T);
      g.drawImage(outline, 0, 0);
      g.globalCompositeOperation = "source-in";
      const q = g.createLinearGradient(0, T, 0, 0);
      q.addColorStop(0, css(low));
      q.addColorStop(1, css(high));
      g.fillStyle = q;
      g.fillRect(0, 0, W, T);
      return c;
    });
    return { left, width: W / H, height: T / H, pictures: [ day, night ], haze };
  }
  const HAZE_DAY = [ [ .945, .905, .845 ], [ .880, .900, .880 ] ];
  const HAZE_NIGHT = [ [ .190, .215, .190 ], [ .075, .155, .175 ] ];
  const finishNow = work => {
    let row = work.next();
    while (!row.done) {
      row = work.next();
    }
    return row.value;
  };
  const round = (v, step) => Math.round(v / step) * step;
  const rockOf = q => ({ shape: q.shape, ratio: round(q.w / q.h, .02), depth: round((q.d ?? q.w * .92) / q.h, .02), turn: round(q.turn, .05), sketch: q.sketch > 0 ? 1 : 0, seed: round(q.seed, 1) });

  const MAX_ROCK_IMAGES = 260;
  /* những số do các màn đặt; lúc đứng thay lớp kia thì chép từ bên ấy sang */
  const newState = () => ({
    books: [],
    camera: { x: 0, zoom: 1, horizon: .385, anchorX: .5, mountainHeight: .42, gap: .7, lift: .055, depth: 0 },
    darkness: 0, axisAngle: 0, reveal: 1, mist: 1, coveredPart: 0,
    bookAlpha: {}, propsAlpha: 1, storkHeight: .47, clearLeft: .10,
    corner: [], cornerLanterns: [], activeBoat: null, extraLanterns: [], hideBookLanterns: false, inkRise: null, gate: 0,
    discFront: 0, halfShift: 0, discX: .8, discY: .2, discRadius: .064, discAlpha: 1,
    farAlpha: 1, lotus: 0, lotusX: null, lotusStep: 0
  });
  const STATE_KEYS = Object.keys(newState());

  class LandscapeStill {
    constructor(canvas, source) {
      this.canvas = canvas;
      this.g = canvas.getContext("2d");
      this.source = source;
      this.isStill = true;
      Object.assign(this, newState(), {
        tiles: new Map, quality: 1, ripples: [], pointer: [ .5, .5 ], time: 20, waterSpeed: 1, flow: 1, carp: 1, hasPendingTiles: false,
        drum: { x: 0, y: 0, r: .1, hole: 0, alpha: 0, spin: 0, mouth: 0, exit: 0, run: 0, lamp: 1 }
      });
      this.farRocks = Painter.layoutFarRocks();
      this.propImages = {};
      this.rockImages = new Map;
      this.queue = [];
      this.moonDisc = V.drawMoon(512);
    }

    /* ---------- khối đá nào chưa có hình thì xếp hàng chờ tô ---------- */

    _rockImage(q) {
      const rock = rockOf(q);
      const key = Object.values(rock).map(v => v.toFixed(2)).join("/");
      const known = this.rockImages.get(key);
      if (known) {
        return known.image;
      }
      const item = { image: null };
      this.rockImages.set(key, item);
      if (this.rockImages.size > MAX_ROCK_IMAGES) {
        this.rockImages.delete(this.rockImages.keys().next().value);
      }
      this.queue.push({ work: bakeRock(rock, q.far ? 190 : 360), item });
      if (this.queue.length === 1) {
        this._work();
      }
      return null;
    }
    _work() {
      setTimeout(() => {
        const job = this.queue[0];
        const t0 = performance.now();
        let row;
        do {
          row = job.work.next();
        } while (!row.done && performance.now() - t0 < 12);
        if (row.done) {
          this.queue.shift();
          job.item.image = row.value;
          /* vẽ lại từng đợt, không phải sau mỗi khối đá */
          if (!this.queue.length || t0 - (this.lastShown || 0) > 180) {
            this.lastShown = t0;
            this.onTileReady?.();
          }
        }
        if (this.queue.length) {
          this._work();
        }
      }, 4);
    }
    _propImage(name, night, height) {
      const k = name + night + height;
      return this.propImages[k] ??= V.drawColoredProp(name, night, height);
    }

    setBooks(ds) {
      Painter.prototype.setBooks.call(this, ds);
    }
    addRipple() {}
    drawActPortrait(b, act, night) {
      const book = this.books.find(q => q.id === b.id);
      const rocks = book && this.getTile(book).rocks;
      const main = rocks && (rocks.find(q => q.peak?.act === act) || rocks.find(q => q.sketch));
      const image = main && this._rockImage(main);
      if (!image) {
        return null;
      }
      const picture = image.pictures[night ? 1 : 0];
      const [c, g] = makeCanvas(picture.width, picture.height);
      g.drawImage(picture, 0, 0);
      /* chân núi tan vào giấy */
      g.globalCompositeOperation = "destination-in";
      const q = g.createLinearGradient(0, c.height, 0, c.height * .72);
      q.addColorStop(0, "transparent");
      q.addColorStop(1, "#000");
      g.fillStyle = q;
      g.fillRect(0, 0, c.width, c.height);
      return c.toDataURL();
    }

    /* ---------- vẽ ---------- */

    _follow() {
      if (this.source) {
        for (const k of STATE_KEYS) {
          if (k in this.source) {
            this[k] = this.source[k];
          }
        }
      }
    }
    placeBook(i) {
      this._follow();
      return Painter.prototype.placeBook.call(this, i);
    }
    toScreenX(x) {
      this._follow();
      return Painter.prototype.toScreenX.call(this, x);
    }
    nightAt() {
      this._follow();
      return Painter.prototype.nightAt.call(this);
    }
    themeAt() {
      return this.nightAt() ? "dark" : "light";
    }

    draw() {
      this._follow();
      const ratio = Math.min(devicePixelRatio || 1, 1.5);
      const { width: W, height: H } = this.canvas.getBoundingClientRect();
      if (!W || !H) {
        return;
      }
      if (this.canvas.width !== Math.round(W * ratio) || this.canvas.height !== Math.round(H * ratio)) {
        this.canvas.width = Math.round(W * ratio);
        this.canvas.height = Math.round(H * ratio);
      }
      const g = this.g;
      const c = this.camera;
      const A = W / H;
      const night = this.nightAt() > 0;
      const shore = (1 - c.horizon) * H;
      const discX = A * this.discX * H;
      const discY = this.discY * H;
      const radius = this.discRadius * H;
      const shift = this.halfShift * H;
      const gradient = (to, a, b, stops) => {
        const q = to.createLinearGradient(0, a, 0, b);
        stops.forEach(([t, m]) => q.addColorStop(t, m));
        return q;
      };
      /* phần dưới nước vẽ vào một tấm riêng, rồi xê từng dải mảnh như nước gợn */
      if (this._water?.[0].width !== Math.ceil(W) || this._water[0].height !== Math.ceil(H)) {
        this._water = makeCanvas(Math.ceil(W), Math.ceil(H));
      }
      const [lower, r] = this._water;
      r.setTransform(1, 0, 0, 1, 0, 0);
      r.clearRect(0, 0, W, H);
      g.setTransform(ratio, 0, 0, ratio, 0, 0);
      g.globalAlpha = 1;

      /* trời, mây, nước */
      const sky = shore - H * .75;
      g.fillStyle = gradient(g, sky, shore, night ?
        [ [ 0, "#0a1720" ], [ .42, "#0e2026" ], [ .78, "#203434" ], [ 1, "#54412a" ] ] :
        [ [ 0, "#bfd0cf" ], [ .42, "#dfe7e2" ], [ .74, "#f1ecdf" ], [ 1, "#f4e0cc" ] ]);
      g.fillRect(0, 0, W, Math.max(0, shore));
      for (let i = 0; i < 34; i++) {
        const y = shore - H * (.20 + .52 * hash(i, 9));
        const w = H * (.10 + .34 * hash(i, 5));
        const x = hash(i, 3) * W;
        g.save();
        g.globalAlpha = x - w * .6 < this.clearLeft * H ? .14 : 1;
        g.translate(x, y);
        g.scale(w, H * (.004 + .007 * hash(i, 7)));
        const q = g.createRadialGradient(0, 0, 0, 0, 0, 1);
        q.addColorStop(0, night ? "rgba(214,154,66,.34)" : "rgba(255,250,238,.80)");
        q.addColorStop(.6, night ? "rgba(190,130,52,.18)" : "rgba(255,248,232,.42)");
        q.addColorStop(1, "rgba(255,240,220,0)");
        g.fillStyle = q;
        g.fillRect(-1, -1, 2, 2);
        g.restore();
      }
      g.fillStyle = gradient(g, shore, shore + H * .5, night ? [ [ 0, "#24332f" ], [ .3, "#0d2027" ], [ 1, "#050f13" ] ] : [ [ 0, "#b9c2bb" ], [ .16, "#6b8786" ], [ .55, "#2a4f55" ], [ 1, "#14343b" ] ]);
      g.fillRect(0, Math.max(0, shore), W, H);

      const drawDisc = (above, isMoon, strength = 1) => {
        if (this.discAlpha < .01) {
          return;
        }
        const y = above ? shore - discY : shore + discY;
        const x = discX + (above ? -shift : shift);
        g.save();
        g.beginPath();
        g.rect(0, above ? 0 : shore, W, above ? Math.max(0, shore) : H);
        g.clip();
        g.globalAlpha = this.discAlpha * strength;
        const q = g.createRadialGradient(x, y, radius * .9, x, y, radius * 3.4);
        const glow = isMoon ? [ .84, .91, .87 ] : above ? [ 1, .93, .78 ] : [ .82, .24, .12 ];
        q.addColorStop(0, css(glow, isMoon || !above ? .34 : .75));
        q.addColorStop(1, css(glow, 0));
        g.fillStyle = q;
        g.fillRect(x - radius * 3.4, y - radius * 3.4, radius * 6.8, radius * 6.8);
        g.beginPath();
        g.arc(x, y, radius, 0, TAU);
        g.clip();
        if (isMoon) {
          g.drawImage(this.moonDisc, x - radius, y - radius, radius * 2, radius * 2);
        } else {
          g.fillStyle = gradient(g, y - radius, y + radius, [ [ 0, "#dc4a30" ], [ 1, "#b02a1b" ] ]);
          g.fillRect(x - radius, y - radius, radius * 2, radius * 2);
        }
        g.restore();
      };

      /* núi, cây, đình và sương, từ xa tới gần; mỗi thứ vẽ thêm một bản lộn ngược xuống nước */
      const nightAt = night ? 1 : 0;
      const put = (picture, x, base, w, h, flip = false) => {
        for (const [to, down] of [ [ g, 1 ], [ r, -1 ] ]) {
          to.save();
          to.translate(x, base);
          to.scale(flip ? -1 : 1, down);
          to.drawImage(picture, flip ? -w : 0, -h, w, h);
          to.restore();
        }
      };
      const alphaBoth = a => {
        g.globalAlpha = r.globalAlpha = clamp(a, 0, 1);
      };
      const scene = this._listScene();
      const placeOf = q => {
        const eye = q.eye || this._eye();
        const k = eye[3] / (eye[2] + q.z);
        return { k: k * H, x: (A * c.anchorX + (q.x - eye[0]) * k) * H, base: (1 - c.horizon + (eye[1] - (q.y || 0)) * k) * H };
      };
      let hasDisc = false;
      for (const q of scene) {
        if (!hasDisc && q.order < 100) {
          hasDisc = true;
          drawDisc(true, night);
        }
        const { k, x, base } = placeOf(q);
        if (q.mist) {
          const top = base - q.h * k * .7;
          const m = night ? [ .190, .215, .190 ] : [ .950, .915, .860 ];
          g.globalAlpha = Math.min(1, q.alpha * .8);
          g.fillStyle = gradient(g, top, base + 2, [ [ 0, css(m, 0) ], [ .8, css(m, .75) ], [ 1, css(m, .25) ] ]);
          g.fillRect(0, top, W, base + 2 - top);
        } else if (q.card) {
          const h = q.h * k;
          const picture = this._propImage(q.card, night, Math.round(clamp(h * ratio, 24, 220) / 16) * 16);
          const w = h * picture.width / picture.height;
          if (x + w > 0 && x - w < W) {
            alphaBoth(q.alpha * (1 - q.haze * .7));
            put(picture, x - w / 2, base, w, h, q.flip);
          }
        } else if (x + q.w * k * 2.2 > 0 && x - q.w * k * 2.2 < W) {
          this._drawRockImage(q, x, base, q.h * k, { alphaBoth, put, nightAt });
        }
      }
      if (!hasDisc) {
        drawDisc(true, night);
      }
      alphaBoth(1);
      /* bóng núi nhạt dần theo độ sâu */
      r.globalCompositeOperation = "destination-in";
      r.fillStyle = gradient(r, shore, shore + H * .44, [ [ 0, `rgba(0,0,0,${night ? .74 : .62})` ], [ .4, `rgba(0,0,0,${night ? .42 : .26})` ], [ 1, "rgba(0,0,0,.03)" ] ]);
      r.fillRect(0, 0, W, H);
      r.globalCompositeOperation = "source-over";
      this._drawWater(g, lower, { W, H, shore, night, discX, radius });
      /* màn đăng nhập thì dưới nước là bóng của chính vật trên trời, nhạt hơn */
      const isDoor = this.discFront > .5;
      drawDisc(false, isDoor ? night : !night, isDoor ? night ? .34 : .82 : 1);
      /* đảo gần có chân thấp hơn mép nước, nên vẽ lại đè lên phần nước vừa phủ */
      for (const q of scene) {
        if (q.order < 100 && !q.mist && !q.card) {
          const { k, x, base } = placeOf(q);
          if (x + q.w * k * 2.2 > 0 && x - q.w * k * 2.2 < W) {
            g.save();
            g.beginPath();
            g.rect(0, shore, W, H);
            g.clip();
            this._drawRockImage(q, x, base, q.h * k, { alphaBoth, put: (picture, X, y, w, h) => g.drawImage(picture, X, y - h, w, h), nightAt });
            g.restore();
          }
        }
      }
      g.globalAlpha = 1;
      const fog = night ? [ .180, .210, .190 ] : [ .950, .920, .870 ];
      const thick = Math.min(1, this.mist) * .6;
      g.fillStyle = gradient(g, shore - H * .07, shore + H * .025, [ [ 0, css(fog, 0) ], [ .72, css(fog, thick) ], [ 1, css(fog, 0) ] ]);
      g.fillRect(0, shore - H * .07, W, H * .095);
      /* cánh cửa đăng nhập đứng trước mọi cảnh vật, ô nhập nằm trên đó */
      if (isDoor && this.discAlpha > .5) {
        drawDisc(true, night);
      }
      if (this.propsAlpha > .01) {
        this._drawProps(g, { A, H, night, scene });
      }
      g.globalAlpha = 1;
    }
    _drawRockImage(q, x, base, h, { alphaBoth, put, nightAt }) {
      const image = this._rockImage(q);
      if (!image) {
        return;
      }
      const box = [ x + image.left * h, base, image.width * h, image.height * h ];
      if (!q.sketch) {
        alphaBoth(q.alpha);
        put(image.haze[nightAt], ...box);
      }
      alphaBoth(q.alpha * (1 - Math.min(.92, q.haze)));
      put(image.pictures[nightAt], ...box);
    }
    _drawWater(g, lower, { W, H, shore, night, discX, radius }) {
      for (let y = Math.max(0, Math.ceil(shore)); y < H; y += 2) {
        const u = (y - shore) / H;
        g.drawImage(lower, 0, y, W, 2, Math.sin(y * .33) * 7 * u + Math.sin(y * .091 + 2) * 12 * u, y, W, 2);
      }
      g.lineCap = "round";
      for (let i = 0; i < 46; i++) {
        const u = Math.pow(hash(i, 41), 1.7) * .42;
        const y = shore + (u + .006) * H;
        const x = i % 3 ? hash(i, 17) * W : discX + (hash(i, 5) - .5) * radius * 2.2;
        const w = (20 + 90 * hash(i, 23)) * (.4 + u * 2);
        if (y > H || y < 0) {
          continue;
        }
        g.strokeStyle = night ? `rgba(226,170,82,${.10 + .16 * hash(i, 7)})` : `rgba(255,240,216,${.12 + .20 * hash(i, 7)})`;
        g.lineWidth = .8 + u * 2;
        g.beginPath();
        g.moveTo(x - w / 2, y);
        g.lineTo(x + w / 2, y);
        g.stroke();
      }
    }
    _drawProps(g, { A, H, night, scene }) {
      const c = this.camera;
      const put = (name, x, y, h, { flip = false, alpha = 1 } = {}) => {
        const a = this._propImage(name, night, Math.max(24, Math.round(h * H * 1.5)));
        const w = h * a.width / a.height;
        g.save();
        g.globalAlpha = clamp(alpha * this.propsAlpha, 0, 1);
        g.translate(x * H, (1 - y - h) * H);
        g.scale(flip ? -1 : 1, 1);
        g.drawImage(a, -w * H / 2, 0, w * H, h * H);
        g.restore();
      };
      if (this.storkHeight < 1) {
        window.LandscapeProps.listSkyLife(this, 0).forEach(([ name, x, y, h, alpha ]) => put(name, x, y, h, { alpha }));
        const first = Math.max(A * .42, this.clearLeft + .03);
        for (let i = 0; i < 7; i++) {
          const m = Math.abs(i - 3);
          put("stork" + i * 3 % 8, first + m * .040 + i % 2 * .010, c.horizon + this.storkHeight + (i - 3) * .019, .037 - .0022 * m);
        }
      }
      if (this.activeBoat) {
        put("boat", this.activeBoat.x, c.horizon - (this.activeBoat.y ?? .056), this.activeBoat.h, { alpha: this.activeBoat.alpha ?? 1 });
      } else {
        put("boat", A * .46, c.horizon - .056 * c.zoom, .08 * c.zoom);
      }
      put("boat", A * .24, c.horizon - .028 * c.zoom, .036 * c.zoom, { flip: true });
      if (!this.hideBookLanterns) {
        this.books.forEach((b, i) => {
          const m = this.bookAlpha[i] ?? 1;
          if (!b.pending || m < .05) {
            return;
          }
          const v = this.placeBook(i);
          const isError = b.pending === "error";
          [ [ -.196, .026, .056 ], [ -.140, .014, .036 ], [ -.236, .010, .028 ] ].slice(0, isError ? 1 : 3).forEach(([dx, dy, h]) =>
            put("lantern", v.x + dx * v.scale * c.mountainHeight / .42, v.base - (dy + .018 + h * .34) * v.scale, h * v.scale, { alpha: m * (isError ? .55 : 1) * (1 - .35 * Math.min(1, v.away)) }));
        });
      }
      this.extraLanterns.forEach(e => put("lantern", e.x, c.horizon - e.y - e.h * .34, e.h, { alpha: e.alpha }));
      if (this.lotus > .5) {
        const side = this.lotusX === null ? 1 : -1;
        Painter.prototype.lotusSpots.call(this).forEach(({ x, show }) => {
          put("lotus", x, -.055 - (1 - this.lotus) * .3, .255, { flip: this.lotusX !== null, alpha: show });
          put("reeds", x + side * .27, -.050, .235, { flip: side > 0, alpha: show });
          put("egret", x + side * .355, .030, .100, { flip: side < 0, alpha: show });
        });
        Painter.prototype.listFish.call(this, 0).filter(q => q.show > .3 && !(this.discFront > .5)).forEach(q => put("carp" + q.i % 8, q.x, q.y, q.h, { flip: q.toRight, alpha: .8 * q.show }));
      }
      if (!night) {
        return;
      }
      /* đom đóm và đèn đình: các đốm sáng đứng yên */
      g.globalCompositeOperation = "lighter";
      const drawGlow = (alpha, x, y, rx, ry, stops) => {
        if (Painter.prototype.isBehindDoor.call(this, x, y)) {
          return;
        }
        g.save();
        g.globalAlpha = clamp(alpha * this.propsAlpha, 0, 1);
        g.translate(x * H, (1 - y) * H);
        g.scale(rx * H, ry * H);
        const q = g.createRadialGradient(0, 0, 0, 0, 0, 1);
        stops.forEach(([t, m]) => q.addColorStop(t, m));
        g.fillStyle = q;
        g.fillRect(-1, -1, 2, 2);
        g.restore();
      };
      const eye = this._eye();
      for (const q of scene.filter(d => d.card === "hall")) {
        const k = eye[3] / (eye[2] + q.z);
        drawGlow(q.alpha * (1 - q.haze), A * c.anchorX + (q.x - eye[0]) * k, c.horizon + (q.y + q.h * .30 - eye[1]) * k, q.h * k * .85, q.h * k * .34, [ [ 0, "rgba(255,170,72,.75)" ], [ .45, "rgba(255,150,60,.34)" ], [ 1, "rgba(255,150,60,0)" ] ]);
      }
      const warm = [ [ 0, "rgba(255,214,150,.95)" ], [ .16, "rgba(255,170,72,.62)" ], [ 1, "rgba(255,150,60,0)" ] ];
      for (const d of this.lamps) {
        const r = Math.max(.013, d.h * .40);
        drawGlow(d.alpha, d.x, d.y, r, r, warm);
        drawGlow(d.alpha * .4, d.x, 2 * c.horizon - d.y, r * 1.1, r * 1.5, warm);
      }
      for (const [ x, y, h, alpha ] of this.storkHeight < 1 ? V.listSkyLanterns(this, 20) : this.cornerLanterns) {
        drawGlow(alpha, x, y + h / 2, h * .32, h * .48, [ [ 0, "rgba(255,206,130,.95)" ], [ .45, "rgba(255,160,70,.60)" ], [ 1, "rgba(255,150,60,0)" ] ]);
      }
      for (const d of V.listFireflies(this, this, 20)) {
        drawGlow(.35 + d.alpha * .65, d.x, d.y, d.h / 2, d.h / 2, [ [ 0, "rgba(240,250,190,1)" ], [ .14, "rgba(205,240,100,.9)" ], [ .24, "rgba(190,230,80,.36)" ], [ 1, "rgba(190,230,80,0)" ] ]);
      }
      g.globalCompositeOperation = "source-over";
    }
  }
  /* cách bày núi, đặt chỗ và xếp cảnh là của tranh thật; ở đây chỉ khác cách tô */
  for (const name of [ "_bookTile", "getTile", "replaceTile", "deleteTile", "_eye", "_bookSpot", "_listScene" ]) {
    LandscapeStill.prototype[name] = Painter.prototype[name];
  }
  Object.defineProperty(LandscapeStill.prototype, "aspect", Object.getOwnPropertyDescriptor(Painter.prototype, "aspect"));

  /* ngọn núi nét phác cho màn trống: núi của một cuốn chưa có chương nào, cắt sát hình */
  const sketchUrls = {};
  LandscapeStill.mountainSketchUrl = night => {
    if (!sketchUrls[night]) {
      const tile = Painter.prototype._bookTile.call(null, { id: "sketch", seed: 71, chapterCount: 0 });
      const rocks = tile.rocks.map(q => ({ ...q, image: finishNow(bakeRock(rockOf(q), 230)) }));
      const left = Math.min(...rocks.map(q => q.x + q.image.left * q.h));
      const right = Math.max(...rocks.map(q => q.x + (q.image.left + q.image.width) * q.h));
      const high = Math.max(...rocks.map(q => q.image.height * q.h));
      const k = Math.min(256 / (right - left), 156 / high);
      [ 0, 1 ].forEach(i => {
        const [c, g] = makeCanvas(260, 160);
        rocks.forEach(q => g.drawImage(q.image.pictures[i], 130 + (q.x + q.image.left * q.h - (left + right) / 2) * k, 160 - q.image.height * q.h * k, q.image.width * q.h * k, q.image.height * q.h * k));
        sketchUrls[Boolean(i)] = c.toDataURL();
      });
    }
    return sketchUrls[night];
  };
  window.LandscapeStill = LandscapeStill;
})();
