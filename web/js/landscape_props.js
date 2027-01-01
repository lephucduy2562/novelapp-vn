/* ==========================================================================
   landscape_props.js — Tranh "Non nước": vẽ các vật nhỏ bằng mã
   Mặt trống đồng, thuyền nan, cánh cò, cá chép, mái đình, cây đa, tre, cau, tháp,
   sen, hoa đăng, đom đóm, mặt trăng. Cùng quy ước chất liệu với
   landscape_mountain.js; đen là giấy trắng che phía sau.
   ========================================================================== */
(function() {
  "use strict";
  const {seededRandom} = window.LandscapeMountain;
  const LINE = (v = 1, a = 1) => `rgba(0,${Math.round(255 * v)},0,${a})`;
  const WASH = (v = 1, a = 1) => `rgba(${Math.round(255 * v)},0,0,${a})`;
  const GLOW = (a = 1) => `rgba(0,0,255,${a})`;
  const PAPER = (a = 1) => `rgba(0,0,0,${a})`;
  const TAU = Math.PI * 2;
  function makeCanvas(w, h) {
    const c = document.createElement("canvas");
    c.width = w;
    c.height = h;
    return [ c, c.getContext("2d") ];
  }
  /* Một nét bút lông qua các điểm: dày mỏng theo hàm width(t), mép hơi rung */
  function brush(g, pts, width, color, r) {
    const P = [];
    const n = Math.max(12, pts.length * 14);
    const at = t => {
      const k = t * (pts.length - 1);
      const i = Math.min(pts.length - 2, Math.floor(k));
      const f = k - i;
      const a = pts[Math.max(0, i - 1)];
      const b = pts[i];
      const c = pts[i + 1];
      const d = pts[Math.min(pts.length - 1, i + 2)];
      const q = j => .5 * (2 * b[j] + (c[j] - a[j]) * f + (2 * a[j] - 5 * b[j] + 4 * c[j] - d[j]) * f * f + (3 * b[j] - a[j] - 3 * c[j] + d[j]) * f * f * f);
      return [ q(0), q(1) ];
    };
    const L = [];
    const R = [];
    for (let i = 0; i <= n; i++) {
      const t = i / n;
      const p = at(t);
      const q = at(Math.min(1, t + .01));
      const o = at(Math.max(0, t - .01));
      let dx = q[0] - o[0];
      let dy = q[1] - o[1];
      const m = Math.hypot(dx, dy) || 1;
      dx /= m;
      dy /= m;
      const w = width(t) * (.88 + .24 * r()) / 2;
      L.push([ p[0] - dy * w, p[1] + dx * w ]);
      R.push([ p[0] + dy * w, p[1] - dx * w ]);
    }
    g.fillStyle = color;
    g.beginPath();
    L.concat(R.reverse()).forEach((p, i) => i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]));
    g.closePath();
    g.fill();
  }
  const taper = (w, e = .7) => t => w * Math.pow(Math.sin(Math.PI * Math.min(1, t * .92 + .08)), e);
  /* ---------- Mặt trống đồng (kiểu Đông Sơn, tự dựng lại từ hoa văn cổ) ---------- */
  function drawDrum(S = 1024) {
    const [c, g] = makeCanvas(S, S);
    const R = S / 2 * .985;
    g.fillStyle = "#000";
    g.fillRect(0, 0, S, S);
    g.translate(S / 2, S / 2);
    g.strokeStyle = "#fff";
    g.fillStyle = "#fff";
    g.lineCap = "round";
    const ring = (r, w = 2) => {
      g.lineWidth = w * S / 1024;
      g.beginPath();
      g.arc(0, 0, r * R, 0, TAU);
      g.stroke();
    };
    const around = (n, f, shift = 0) => {
      for (let i = 0; i < n; i++) {
        g.save();
        g.rotate((i + shift) / n * TAU);
        f(i);
        g.restore();
      }
    };
    /* ngôi sao 14 cánh */
    g.beginPath();
    for (let i = 0; i < 28; i++) {
      const a = i / 28 * TAU - Math.PI / 2;
      const r = (i % 2 ? .088 : .245) * R;
      g[i ? "lineTo" : "moveTo"](Math.cos(a) * r, Math.sin(a) * r);
    }
    g.closePath();
    g.fill();
    /* họa tiết lông công giữa các cánh */
    around(14, () => {
      g.lineWidth = 2.2 * S / 1024;
      for (const k of [ 0, 1, 2 ]) {
        const y = -(.238 - k * .032) * R;
        const w = (.036 - k * .010) * R;
        g.beginPath();
        g.moveTo(-w, y);
        g.lineTo(0, y + .040 * R);
        g.lineTo(w, y);
        g.stroke();
      }
      g.beginPath();
      g.arc(0, -.226 * R, .006 * R, 0, TAU);
      g.fill();
    }, .5);
    ring(.262, 3);
    ring(.274);
    const linkedCircles = (r, n, s) => {
      around(n, () => {
        g.lineWidth = 2 * S / 1024;
        g.beginPath();
        g.arc(0, -r * R, s * R, 0, TAU);
        g.stroke();
        g.beginPath();
        g.arc(0, -r * R, s * .32 * R, 0, TAU);
        g.fill();
        const b = TAU / n;
        g.beginPath();
        g.moveTo(Math.cos(-Math.PI / 2) * s * R * .8, -r * R - s * R * .7);
        g.lineTo(Math.sin(b) * r * R - s * R * .8, -Math.cos(b) * r * R + s * R * .7);
        g.stroke();
      });
    };
    const ticks = (r0, r1, n, w = 2) => around(n, () => {
      g.lineWidth = w * S / 1024;
      g.beginPath();
      g.moveTo(0, -r0 * R);
      g.lineTo(0, -r1 * R);
      g.stroke();
    });
    const teeth = (r0, r1, n) => around(n, () => {
      const b = Math.PI / n * r1 * R * .92;
      g.beginPath();
      g.moveTo(-b, -r0 * R);
      g.lineTo(b, -r0 * R);
      g.lineTo(0, -r1 * R);
      g.closePath();
      g.fill();
    });
    linkedCircles(.300, 40, .0135);
    ring(.326);
    ring(.336, 3);
    /* hồi văn chữ S gãy */
    around(36, () => {
      g.lineWidth = 2.4 * S / 1024;
      const y = -.362 * R;
      const u = .0115 * R;
      g.beginPath();
      g.moveTo(-1.6 * u, y + u);
      g.lineTo(-1.6 * u, y - u);
      g.lineTo(0, y - u);
      g.lineTo(0, y + u);
      g.lineTo(1.6 * u, y + u);
      g.lineTo(1.6 * u, y - u);
      g.stroke();
    });
    ring(.386, 3);
    ring(.396);
    /* chim Lạc: mỏ dài, mào ngược, cánh xòe, đuôi rẻ quạt; bay ngược chiều kim đồng hồ */
    const drawBird = k => {
      const u = k * R;
      g.lineWidth = 2 * S / 1024;
      g.beginPath();
      g.moveTo(-1.18 * u, .02 * u);
      g.lineTo(-.60 * u, .13 * u);
      g.quadraticCurveTo(-.50 * u, .17 * u, -.40 * u, .12 * u);
      g.quadraticCurveTo(-.10 * u, .42 * u, .06 * u, .40 * u);
      g.quadraticCurveTo(-.10 * u, .22 * u, -.18 * u, .08 * u);
      g.quadraticCurveTo(.12 * u, .10 * u, .42 * u, .05 * u);
      g.lineTo(1.10 * u, .22 * u);
      g.lineTo(1.02 * u, -.02 * u);
      g.lineTo(1.10 * u, -.24 * u);
      g.lineTo(.40 * u, -.09 * u);
      g.quadraticCurveTo(0, -.14 * u, -.34 * u, -.04 * u);
      g.lineTo(-.60 * u, .02 * u);
      g.closePath();
      g.fill();
      for (const s of [ 1, -1 ]) {
        g.beginPath();
        g.moveTo(-.16 * u, s * .06 * u);
        g.lineTo(.30 * u, s * .92 * u);
        g.lineTo(.42 * u, s * .82 * u);
        g.lineTo(.34 * u, s * .06 * u);
        g.closePath();
        g.fill();
      }
      g.strokeStyle = g.fillStyle = "#000";
      g.beginPath();
      g.arc(-.52 * u, .09 * u, .042 * u, 0, TAU);
      g.fill();
      g.lineWidth = .035 * u;
      for (const s of [ 1, -1 ]) {
        for (const q of [ .10, .19, .28 ]) {
          g.beginPath();
          g.moveTo(q * u, s * .13 * u);
          g.lineTo((q * .55 + .22) * u, s * .74 * u);
          g.stroke();
        }
      }
      for (const y of [ .10, 0, -.10 ]) {
        g.beginPath();
        g.moveTo(.56 * u, y * .4 * u);
        g.lineTo(1.02 * u, y * 1.3 * u);
        g.stroke();
      }
      g.strokeStyle = g.fillStyle = "#fff";
    };
    around(14, () => {
      g.translate(0, -.478 * R);
      g.scale(1, -1);
      drawBird(.078);
    });
    ring(.560);
    ring(.570, 3);
    ticks(.580, .606, 180);
    ring(.614);
    linkedCircles(.638, 72, .0145);
    ring(.662);
    ticks(.670, .696, 210);
    ring(.704, 3);
    ring(.714);
    around(28, () => {
      g.translate(0, -.778 * R);
      g.scale(1, -1);
      drawBird(.058);
    });
    ring(.842);
    ring(.852, 3);
    linkedCircles(.878, 96, .0145);
    ring(.902);
    teeth(.912, .952, 96);
    ring(.960, 2);
    ring(.985, 7);
    return c;
  }
  /* ---------- Các vật nhỏ, mỗi vật một ô trong một tấm ---------- */
  const PROPS = {};
  let sheet = null;
  function drawPropSheet() {
    if (sheet) {
      return sheet;
    }
    const W = 2048;
    const H = 2600;
    const [c, g] = makeCanvas(W, H);
    const r = seededRandom(77);
    const o = (name, x, y, w, h, f) => {
      PROPS[name] = { u0: x / W, v0: y / H, u1: (x + w) / W, v1: (y + h) / H, ratio: w / h };
      g.save();
      g.beginPath();
      g.rect(x, y, w, h);
      g.clip();
      g.translate(x, y);
      f(w, h);
      g.restore();
    };
    g.lineCap = "round";
    g.lineJoin = "round";
    /* thuyền nan, người đội nón lá chống sào, đèn ở mũi */
    o("boat", 0, 0, 700, 380, (w, h) => {
      const y = 292;
      g.fillStyle = PAPER(.9);
      g.beginPath();
      g.moveTo(70, y - 36);
      g.quadraticCurveTo(340, y + 52, 640, y - 44);
      g.quadraticCurveTo(350, y - 2, 70, y - 36);
      g.fill();
      brush(g, [ [ 62, y - 42 ], [ 180, y + 8 ], [ 340, y + 28 ], [ 500, y + 10 ], [ 650, y - 50 ] ], t => 9 + 30 * Math.sin(Math.PI * t), LINE(.95), r);
      brush(g, [ [ 70, y - 40 ], [ 200, y - 8 ], [ 340, y + 2 ], [ 500, y - 10 ], [ 642, y - 48 ] ], taper(6), LINE(.6), r);
      for (let i = 0; i < 13; i++) {
        const x = 130 + i * 36;
        brush(g, [ [ x, y - 14 + 14 * Math.sin((x - 60) / 590 * Math.PI) ], [ x + 10, y + 26 * Math.sin((x - 60) / 590 * Math.PI) ] ], () => 2.4, PAPER(.55), r);
      }
      /* mui thuyền */
      g.fillStyle = WASH(.85);
      g.beginPath();
      g.moveTo(330, y - 2);
      g.quadraticCurveTo(334, y - 74, 408, y - 78);
      g.quadraticCurveTo(478, y - 74, 486, y - 8);
      g.closePath();
      g.fill();
      for (let i = 0; i < 6; i++) {
        brush(g, [ [ 338 + i * 29, y - 4 ], [ 346 + i * 25, y - 56 - 8 * Math.sin(i) ], [ 372 + i * 15, y - 76 ] ], taper(5), LINE(.8), r);
        /* người */
        }
      brush(g, [ [ 196, y - 4 ], [ 190, y - 60 ], [ 200, y - 104 ] ], t => 34 - 12 * t, LINE(.95), r);
      brush(g, [ [ 208, y ], [ 212, y - 44 ] ], () => 15, LINE(.9), r);
      brush(g, [ [ 200, y - 98 ], [ 178, y - 78 ], [ 160, y - 92 ] ], () => 9, LINE(.9), r);
      brush(g, [ [ 204, y - 96 ], [ 184, y - 60 ], [ 154, y - 60 ] ], () => 8, LINE(.85), r);
      g.fillStyle = LINE(.9);
      g.beginPath();
      g.arc(200, y - 118, 13, 0, TAU);
      g.fill();
      g.fillStyle = PAPER(1);
      g.beginPath();
      g.moveTo(160, y - 118);
      g.quadraticCurveTo(200, y - 106, 242, y - 120);
      g.lineTo(203, y - 156);
      g.closePath();
      g.fill();
      brush(g, [ [ 158, y - 118 ], [ 200, y - 107 ], [ 244, y - 120 ] ], taper(6), LINE(.95), r);
      brush(g, [ [ 162, y - 119 ], [ 203, y - 158 ], [ 241, y - 121 ] ], () => 4, LINE(.9), r);
      brush(g, [ [ 182, y - 114 ], [ 203, y - 154 ] ], () => 2, LINE(.5), r);
      brush(g, [ [ 222, y - 114 ], [ 203, y - 154 ] ], () => 2, LINE(.5), r);
      brush(g, [ [ 120, y + 70 ], [ 150, y - 70 ], [ 182, y - 250 ] ], () => 5, LINE(.85), r);
      /* đèn mũi thuyền */
      brush(g, [ [ 600, y - 36 ], [ 612, y - 96 ], [ 592, y - 108 ] ], () => 4, LINE(.9), r);
      g.fillStyle = GLOW(.95);
      g.beginPath();
      g.ellipse(590, y - 84, 11, 16, 0, 0, TAU);
      g.fill();
      const q = g.createRadialGradient(590, y - 84, 4, 590, y - 84, 74);
      q.addColorStop(0, GLOW(.55));
      q.addColorStop(1, GLOW(0));
      g.fillStyle = q;
      g.fillRect(500, y - 180, 180, 190);
    });
    /* cánh cò: 8 nhịp vỗ, đầu cánh vỗ trễ hơn khuỷu một chút */
    for (let k = 0; k < 8; k++) {
      o("stork" + k, 720 + k % 4 * 220, Math.floor(k / 4) * 190, 220, 190, () => {
        const y = 104;
        const p = k / 8 * TAU;
        const u = Math.sin(p) * 46 + 8;
        const v = Math.sin(p - .75) * 44;
        const drawWing = (x, s, strength) => {
          const kx = x + 26 * s;
          const ky = y - u;
          const tx = x + 74 * s + 8;
          const ty = y - u - v;
          g.beginPath();
          g.moveTo(x - 7, y);
          g.quadraticCurveTo(x + 4 * s, y - u * .75, kx, ky);
          g.quadraticCurveTo(x + 52 * s, ky - v * .35 - 4, tx, ty);
          g.quadraticCurveTo(x + 52 * s + 9, ky - v * .10 + 12, kx + 15, ky + 17);
          g.quadraticCurveTo(x + 24, y - u * .25 + 6, x + 23, y + 5);
          g.closePath();
          g.fillStyle = WASH(strength);
          g.fill();
          brush(g, [ [ x - 6, y - 1 ], [ kx - 1, ky ], [ tx, ty ] ], taper(5), LINE(.85), r);
          g.save();
          g.clip();
          const q = g.createLinearGradient(kx, ky, tx, ty);
          q.addColorStop(.35, LINE(.9, 0));
          q.addColorStop(1, LINE(.95, .95));
          g.fillStyle = q;
          g.fillRect(0, 0, 220, 190);
          g.restore();
        };
        drawWing(100, .78, .34);
        brush(g, [ [ 134, y + 4 ], [ 168, y + 9 ], [ 204, y + 10 ] ], () => 3.2, LINE(.8), r);
        g.fillStyle = WASH(.30);
        g.beginPath();
        g.moveTo(70, y - 5);
        g.quadraticCurveTo(100, y - 13, 146, y + 5);
        g.quadraticCurveTo(104, y + 19, 70, y + 6);
        g.closePath();
        g.fill();
        brush(g, [ [ 72, y + 6 ], [ 104, y + 14 ], [ 148, y + 5 ] ], taper(3.6), LINE(.75), r);
        brush(g, [ [ 80, y + 1 ], [ 64, y + 8 ], [ 56, y - 5 ], [ 44, y - 5 ] ], t => 9 - 3 * t, LINE(.62), r);
        brush(g, [ [ 46, y - 6 ], [ 18, y - 1 ] ], t => 4.6 - 3.6 * t, LINE(.95), r);
        drawWing(104, 1, .42);
      });
      /* cá chép nhìn từ trên xuống: 8 nhịp quẫy */
      }
    for (let k = 0; k < 8; k++) {
      o("carp" + k, 1610 + k % 2 * 219, 970 + Math.floor(k / 2) * 140, 219, 140, () => {
        const p = k / 8 * TAU;
        const y0 = 70;
        const bodyPoint = t => [ 18 + 142 * t, y0 + 15 * t * t * Math.sin(p - t * 3.4) ];
        const bodyWidth = t => 17 * Math.pow(Math.sin(Math.PI * Math.min(1, t * .80 + .115)), .72) * (1 - .32 * t);
        const bodyAngle = t => {
          const m = bodyPoint(t - .02);
          const n = bodyPoint(t + .02);
          return Math.atan2(n[1] - m[1], n[0] - m[0]);
        };
        /* đuôi và vây như lụa */
        const [dx, dy] = bodyPoint(1);
        const tailAngle = bodyAngle(1) + .30 * Math.sin(p - 4.2);
        for (const s of [ 1, -1 ]) {
          g.save();
          g.translate(dx - 3, dy);
          g.rotate(tailAngle);
          g.beginPath();
          g.moveTo(-4, 0);
          g.quadraticCurveTo(20, s * 5, 50, s * 25);
          g.quadraticCurveTo(36, s * 7, 26, 0);
          g.closePath();
          g.fillStyle = WASH(.5, .75);
          g.fill();
          for (const q of [ .25, .5, .75, 1 ]) {
            brush(g, [ [ 0, 0 ], [ 20, s * 5 * q ], [ 28 + 22 * q, s * 25 * q ] ], u => 3 - 2.2 * u, LINE(.7, .8), r);
          }
          g.restore();
        }
        for (const [t, l, m] of [ [ .30, 30, 1 ], [ .62, 17, .8 ] ]) {
          const [x, y] = bodyPoint(t);
          const a = bodyAngle(t);
          for (const s of [ 1, -1 ]) {
            g.save();
            g.translate(x, y);
            g.rotate(a);
            const v = .16 * Math.sin(p + s) * s;
            g.rotate(v);
            g.beginPath();
            g.moveTo(-4, s * 10);
            g.quadraticCurveTo(6, s * (12 + l), l * .95, s * (12 + l * .82));
            g.quadraticCurveTo(l * .6, s * 14, 10, s * 9);
            g.closePath();
            g.fillStyle = WASH(.45, .7 * m);
            g.fill();
            for (const q of [ .35, .7, 1 ]) {
              brush(g, [ [ 0, s * 11 ], [ l * .4 * q + 3, s * (12 + l * .6) ], [ l * .92 * q, s * (12 + l * .82) ] ], u => 2.4 - 1.6 * u, LINE(.65, .75), r);
            }
            g.restore();
          }
        }
        /* thân */
        const L = [];
        const R = [];
        for (let i = 0; i <= 26; i++) {
          const t = i / 26;
          const [x, y] = bodyPoint(t);
          const a = bodyAngle(t);
          const w = bodyWidth(t);
          L.push([ x - Math.sin(a) * w, y + Math.cos(a) * w ]);
          R.push([ x + Math.sin(a) * w, y - Math.cos(a) * w ]);
        }
        g.beginPath();
        L.concat([ ...R ].reverse()).forEach((q, i) => i ? g.lineTo(q[0], q[1]) : g.moveTo(q[0], q[1]));
        g.closePath();
        g.fillStyle = PAPER(1);
        g.fill();
        g.fillStyle = WASH(.55);
        g.fill();
        g.save();
        g.clip();
        g.strokeStyle = LINE(.62, .8);
        g.lineWidth = 1.5;
        for (let i = 0; i < 13; i++) {
          const t = .24 + i * .056;
          const [x, y] = bodyPoint(t);
          const a = bodyAngle(t);
          for (let j = -2; j <= 2; j++) {
            const e = j * 7 + i % 2 * 3.5;
            g.beginPath();
            g.arc(x - Math.sin(a) * e, y + Math.cos(a) * e, 5, a - 1.35, a + 1.35);
            g.stroke();
          }
        }
        {
          const [x, y] = bodyPoint(.12);
          g.fillStyle = GLOW(.62);
          g.beginPath();
          g.ellipse(x + 3, y, 13, 9, 0, 0, TAU);
          g.fill();
          const [x2, y2] = bodyPoint(.55);
          g.fillStyle = GLOW(.38);
          g.beginPath();
          g.ellipse(x2, y2, 17, 8, bodyAngle(.55), 0, TAU);
          g.fill();
        }
        g.restore();
        brush(g, L, taper(3.4), LINE(.95), r);
        brush(g, R, taper(3.4), LINE(.95), r);
        brush(g, [ bodyPoint(.34), bodyPoint(.55), bodyPoint(.8) ], taper(3.4), LINE(.85), r);
        for (const s of [ 1, -1 ]) {
          const [x, y] = bodyPoint(.07);
          g.fillStyle = LINE(1);
          g.beginPath();
          g.arc(x + 2, y + s * 8, 2.3, 0, TAU);
          g.fill();
          brush(g, [ [ x - 8, y + s * 4 ], [ x - 17, y + s * 10 ], [ x - 15, y + s * 17 ] ], () => 1.6, LINE(.8), r);
        }
      });
      /* mái đình: mái dài, bốn đầu đao cong */
      }
    o("hall", 0, 400, 760, 400, () => {
      const y = 330;
      g.fillStyle = PAPER(1);
      g.fillRect(170, y - 110, 420, 104);
      g.fillStyle = GLOW(.42);
      g.fillRect(178, y - 92, 404, 78);
      for (let i = 0; i < 8; i++) {
        brush(g, [ [ 186 + i * 55.5, y - 112 ], [ 186 + i * 55.5, y - 6 ] ], () => 9, LINE(.95), r);
      }
      brush(g, [ [ 186, y - 40 ], [ 574, y - 40 ] ], () => 3, LINE(.7), r);
      brush(g, [ [ 130, y ], [ 380, y + 3 ], [ 632, y ] ], () => 13, LINE(.8), r);
      brush(g, [ [ 96, y + 18 ], [ 380, y + 21 ], [ 668, y + 17 ] ], () => 8, LINE(.55), r);
      /* mái */
      const roof = new Path2D;
      roof.moveTo(262, y - 246);
      roof.quadraticCurveTo(380, y - 232, 500, y - 246);
      roof.quadraticCurveTo(556, y - 160, 700, y - 146);
      roof.quadraticCurveTo(640, y - 108, 560, y - 104);
      roof.quadraticCurveTo(380, y - 92, 202, y - 104);
      roof.quadraticCurveTo(122, y - 108, 60, y - 146);
      roof.quadraticCurveTo(206, y - 160, 262, y - 246);
      g.fillStyle = PAPER(1);
      g.fill(roof);
      g.fillStyle = WASH(.95);
      g.fill(roof);
      g.save();
      g.clip(roof);
      for (let i = 0; i < 46; i++) {
        const t = i / 45;
        const a = 262 + 238 * t;
        const b = 70 + 620 * t;
        brush(g, [ [ a, y - 246 ], [ a + (b - a) * .42, y - 180 ], [ b, y - 96 ] ], () => 3.4, LINE(.62 + .3 * r()), r);
      }
      g.restore();
      brush(g, [ [ 42, y - 176 ], [ 66, y - 140 ], [ 150, y - 108 ], [ 380, y - 92 ], [ 610, y - 108 ], [ 698, y - 140 ], [ 722, y - 176 ] ], t => 12 + 5 * Math.sin(Math.PI * t), LINE(1), r);
      brush(g, [ [ 238, y - 268 ], [ 264, y - 246 ], [ 380, y - 234 ], [ 498, y - 246 ], [ 526, y - 268 ] ], () => 13, LINE(1), r);
      brush(g, [ [ 262, y - 244 ], [ 206, y - 164 ], [ 64, y - 142 ] ], () => 7, LINE(.95), r);
      brush(g, [ [ 500, y - 244 ], [ 556, y - 164 ], [ 698, y - 142 ] ], () => 7, LINE(.95), r);
      brush(g, [ [ 380, y - 236 ], [ 380, y - 266 ] ], () => 6, LINE(1), r);
      g.fillStyle = GLOW(.95);
      g.beginPath();
      g.arc(380, y - 272, 13, 0, TAU);
      g.fill();
    });
    /* cây đa: thân bạnh, rễ buông, tán chấm mực */
    o("banyan", 780, 400, 560, 560, () => {
      const y = 530;
      brush(g, [ [ 300, y ], [ 286, y - 90 ], [ 270, y - 190 ], [ 240, y - 280 ] ], t => 66 - 36 * t, LINE(.9), r);
      brush(g, [ [ 256, y ], [ 272, y - 80 ], [ 288, y - 190 ], [ 330, y - 290 ] ], t => 42 - 22 * t, LINE(.85), r);
      brush(g, [ [ 340, y + 2 ], [ 312, y - 60 ], [ 296, y - 150 ] ], t => 26 - 10 * t, LINE(.8), r);
      for (const q of [ [ [ 262, y - 200 ], [ 190, y - 260 ], [ 110, y - 290 ] ], [ [ 300, y - 210 ], [ 380, y - 270 ], [ 460, y - 280 ] ], [ [ 270, y - 240 ], [ 250, y - 330 ], [ 270, y - 410 ] ], [ [ 320, y - 270 ], [ 390, y - 350 ], [ 420, y - 400 ] ], [ [ 240, y - 270 ], [ 170, y - 350 ], [ 150, y - 390 ] ] ]) {
        brush(g, q, t => 20 - 15 * t, LINE(.85), r);
      }
      for (let i = 0; i < 13; i++) {
        const x = 118 + i * 28;
        brush(g, [ [ x, y - 270 ], [ x + 5 * Math.sin(i), y - 170 ], [ x + 3, y - 60 - 90 * r() ] ], () => 2.6, LINE(.55), r);
      }
      const crowns = [ [ 280, 130, 150, 80 ], [ 150, 215, 118, 66 ], [ 420, 200, 118, 68 ], [ 90, 270, 74, 40 ], [ 490, 268, 62, 38 ], [ 270, 220, 130, 60 ] ];
      for (const [x, yy, a, b] of crowns) {
        const q = g.createRadialGradient(x, yy, 6, x, yy, a);
        q.addColorStop(0, WASH(.9, .85));
        q.addColorStop(.7, WASH(.8, .55));
        q.addColorStop(1, WASH(.7, 0));
        g.fillStyle = q;
        g.save();
        g.translate(x, yy);
        g.scale(1, b / a);
        g.translate(-x, -yy);
        g.beginPath();
        g.arc(x, yy, a, 0, TAU);
        g.fill();
        g.restore();
        for (let i = 0; i < 210; i++) {
          const t = r() * TAU;
          const d = Math.sqrt(r());
          const px = x + Math.cos(t) * a * d;
          const py = yy + Math.sin(t) * b * d;
          g.fillStyle = LINE(.55 + .45 * r(), .55 + .45 * r());
          g.beginPath();
          g.ellipse(px, py, 5 + 9 * r(), 3 + 4 * r(), -.3 + .6 * r(), 0, TAU);
          g.fill();
        }
      }
    });
    /* khóm tre và cau */
    o("bamboo", 1360, 400, 340, 520, () => {
      const y = 512;
      for (let i = 0; i < 11; i++) {
        const x = 130 + i * 9 + 8 * r();
        const l = (i - 5) * 26 + 20 * r() - 6;
        const h = 330 + 130 * r();
        brush(g, [ [ x, y ], [ x + l * .25, y - h * .5 ], [ x + l, y - h * .92 ], [ x + l * 1.9 + 10, y - h * .86 ] ], t => 7 - 5.4 * t, LINE(.8), r);
        for (let k = 0; k < 22; k++) {
          const t = .42 + .58 * r();
          const px = x + l * (t < .92 ? t * t * 1.05 : t * 1.5);
          const py = y - h * Math.min(.93, t);
          const a = (r() < .5 ? 1 : -1) * (.25 + .8 * r());
          const d = 26 + 26 * r();
          brush(g, [ [ px, py ], [ px + Math.sin(a) * d * .6, py + d * .30 ], [ px + Math.sin(a) * d * 1.15, py + d * .95 ] ], taper(6.5), LINE(.5 + .5 * r(), .9), r);
        }
      }
    });
    o("areca", 1710, 400, 330, 560, () => {
      const y = 552;
      [ [ 110, 400, -12 ], [ 176, 480, 6 ], [ 236, 350, 20 ] ].forEach(([x, h, l]) => {
        brush(g, [ [ x, y ], [ x + l * .4, y - h * .5 ], [ x + l, y - h ] ], () => 8.5, LINE(.85), r);
        const cx = x + l;
        const cy = y - h;
        brush(g, [ [ cx, cy ], [ cx, cy - 26 ] ], () => 13, LINE(.7), r);
        for (let i = 0; i < 9; i++) {
          const a = -Math.PI * (.02 + .96 * i / 8);
          const d = 74 + 14 * r();
          const ex = cx + Math.cos(a) * d;
          const ey = cy - 20 + Math.sin(a) * d * .55 + 34 * Math.abs(Math.cos(a));
          brush(g, [ [ cx, cy - 20 ], [ (cx + ex) / 2, (cy - 20 + ey) / 2 - 20 ], [ ex, ey ] ], taper(5), LINE(.95), r);
          for (let k = 2; k < 11; k++) {
            const t = k / 11;
            const px = cx + (ex - cx) * t;
            const py = cy - 20 + (ey - cy + 20) * t - 20 * 4 * t * (1 - t) * .5;
            brush(g, [ [ px, py ], [ px + Math.cos(a) * 7, py + 18 ] ], taper(3.4), LINE(.8), r);
          }
        }
      });
    });
    /* tháp gạch nhiều tầng */
    o("tower", 0, 820, 220, 620, () => {
      let y = 600;
      let w = 116;
      for (let i = 0; i < 9; i++) {
        const h = 54 - i * 2.6;
        g.fillStyle = PAPER(1);
        g.fillRect(110 - w / 2, y - h, w, h);
        g.fillStyle = WASH(.55);
        g.fillRect(110 - w / 2, y - h, w, h);
        g.fillStyle = WASH(1);
        g.fillRect(110 + w * .12, y - h, w * .38, h);
        g.fillStyle = GLOW(.8);
        g.beginPath();
        g.arc(110, y - h * .42, 6.5 - i * .3, Math.PI, 0);
        g.lineTo(110 + 6.5 - i * .3, y - h * .12);
        g.lineTo(110 - 6.5 + i * .3, y - h * .12);
        g.fill();
        brush(g, [ [ 110 - w * .66, y - h - 5 ], [ 110 - w * .45, y - h + 1 ], [ 110 + w * .45, y - h + 1 ], [ 110 + w * .66, y - h - 5 ] ], () => 8 - i * .4, LINE(.98), r);
        brush(g, [ [ 110 - w / 2, y ], [ 110 - w / 2, y - h ] ], () => 3, LINE(.85), r);
        brush(g, [ [ 110 + w / 2, y ], [ 110 + w / 2, y - h ] ], () => 4, LINE(.95), r);
        y -= h;
        w *= .885;
      }
      brush(g, [ [ 110, y ], [ 110, y - 58 ] ], t => 9 - 7 * t, LINE(1), r);
    });
    /* hoa đăng: đèn giấy hình sen */
    o("lantern", 240, 980, 420, 420, () => {
      const x = 210;
      const y = 280;
      const q = g.createRadialGradient(x, y - 30, 6, x, y - 30, 200);
      q.addColorStop(0, GLOW(.75));
      q.addColorStop(.35, GLOW(.26));
      q.addColorStop(1, GLOW(0));
      g.fillStyle = q;
      g.fillRect(0, 0, 420, 420);
      const drawWing = (dx, turn, s, m) => {
        g.save();
        g.translate(x + dx, y + 26);
        g.rotate(turn);
        g.scale(s, s);
        g.beginPath();
        g.moveTo(0, 0);
        g.bezierCurveTo(-34, -24, -30, -78, 0, -112);
        g.bezierCurveTo(30, -78, 34, -24, 0, 0);
        g.fillStyle = PAPER(1);
        g.fill();
        g.fillStyle = GLOW(m);
        g.fill();
        g.strokeStyle = LINE(.75, .9);
        g.lineWidth = 2.6;
        g.stroke();
        g.beginPath();
        g.moveTo(0, -8);
        g.lineTo(0, -84);
        g.strokeStyle = LINE(.4, .6);
        g.lineWidth = 1.6;
        g.stroke();
        g.restore();
      };
      drawWing(0, 0, 1.04, .72);
      drawWing(-26, -.36, 1, .66);
      drawWing(26, .36, 1, .66);
      drawWing(-44, -.80, .92, .56);
      drawWing(44, .80, .92, .56);
      drawWing(-18, -.2, .72, .92);
      drawWing(18, .2, .72, .92);
      drawWing(0, 0, .60, 1);
      drawWing(-50, -1.22, .72, .5);
      drawWing(50, 1.22, .72, .5);
      g.fillStyle = LINE(.75);
      g.beginPath();
      g.ellipse(x, y + 30, 92, 15, 0, 0, Math.PI);
      g.fill();
    });
    /* sen ở gần: lá lớn, búp, hoa — đặt ở góc tranh */
    o("lotus", 700, 980, 900, 540, () => {
      const drawLeaf = (x, y, a, b, turn, strength) => {
        g.save();
        g.translate(x, y);
        g.rotate(turn);
        const q = g.createRadialGradient(-a * .2, -b * .2, 4, 0, 0, a);
        q.addColorStop(0, WASH(.35, .96));
        q.addColorStop(.55, WASH(.65 * strength, .97));
        q.addColorStop(1, WASH(1 * strength, .98));
        g.fillStyle = q;
        g.beginPath();
        for (let i = 0; i <= 60; i++) {
          const t = i / 60 * TAU;
          const k = 1 + .045 * Math.sin(t * 7 + x) + .03 * Math.sin(t * 13);
          g[i ? "lineTo" : "moveTo"](Math.cos(t) * a * k, Math.sin(t) * b * k);
        }
        g.closePath();
        g.fill();
        for (let i = 0; i < 17; i++) {
          const t = i / 17 * TAU + .1;
          brush(g, [ [ -a * .06, -b * .06 ], [ Math.cos(t) * a * .5, Math.sin(t) * b * .5 - 3 ], [ Math.cos(t) * a * .95, Math.sin(t) * b * .95 ] ], u => 5.5 - 3.6 * u, LINE(.55, .75), r);
        }
        g.strokeStyle = LINE(.8, .85);
        g.lineWidth = 5;
        g.beginPath();
        g.ellipse(0, 0, a * .99, b * .99, 0, .3, 4.1);
        g.stroke();
        g.restore();
      };
      const drawStem = p => brush(g, p, () => 7.5, LINE(.7), r);
      drawStem([ [ 250, 540 ], [ 262, 420 ], [ 236, 300 ] ]);
      drawStem([ [ 560, 540 ], [ 540, 380 ], [ 566, 210 ] ]);
      drawStem([ [ 430, 540 ], [ 452, 360 ], [ 420, 150 ] ]);
      drawStem([ [ 720, 540 ], [ 742, 440 ], [ 724, 372 ] ]);
      drawLeaf(210, 330, 196, 74, -.10, .95);
      drawLeaf(730, 388, 168, 56, .08, .85);
      drawLeaf(120, 470, 190, 62, .05, 1);
      drawLeaf(470, 494, 236, 66, -.03, 1);
      drawLeaf(830, 506, 150, 44, .03, .9);
      const drawPetal = (x, y, turn, s, m = .32) => {
        g.save();
        g.translate(x, y);
        g.rotate(turn);
        g.scale(s, s);
        g.beginPath();
        g.moveTo(0, 0);
        g.bezierCurveTo(-46, -34, -38, -104, 0, -150);
        g.bezierCurveTo(38, -104, 46, -34, 0, 0);
        g.fillStyle = PAPER(1);
        g.fill();
        const q = g.createLinearGradient(0, -150, 0, 0);
        q.addColorStop(0, GLOW(m + .42));
        q.addColorStop(.6, GLOW(m * .4));
        q.addColorStop(1, GLOW(.03));
        g.fillStyle = q;
        g.fill();
        g.strokeStyle = LINE(.62, .8);
        g.lineWidth = 2.6;
        g.stroke();
        for (const k of [ -13, 0, 13 ]) {
          g.beginPath();
          g.moveTo(k * .4, -14);
          g.quadraticCurveTo(k * 1.3, -70, k * .3, -132);
          g.strokeStyle = LINE(.3, .45);
          g.lineWidth = 1.4;
          g.stroke();
        }
        g.restore();
      };
      drawPetal(566, 222, -1.02, .92);
      drawPetal(566, 222, 1.02, .92);
      drawPetal(566, 222, -.62, 1);
      drawPetal(566, 222, .62, 1);
      drawPetal(566, 222, -.3, 1.04);
      drawPetal(566, 222, .3, 1.04);
      drawPetal(566, 222, 0, 1.06);
      drawPetal(566, 226, -.78, .7);
      drawPetal(566, 226, .78, .7);
      drawPetal(566, 228, -.34, .72);
      drawPetal(566, 228, .34, .72);
      drawPetal(420, 160, -.10, .74, .5);
      drawPetal(420, 162, .12, .70, .5);
      drawPetal(420, 162, 0, .78, .5);
    });
    /* đom đóm: một đốm sáng nhỏ có quầng; đèn đình: ánh đèn lọt qua các cột, cùng khung với mái đình nhưng nhỏ bằng nửa */
    o("firefly", 1620, 10, 160, 160, () => {
      const q = g.createRadialGradient(80, 80, 0, 80, 80, 80);
      for (const [t, a] of [ [ 0, 1 ], [ .075, 1 ], [ .13, .56 ], [ .32, .20 ], [ .62, .06 ], [ 1, 0 ] ]) {
        q.addColorStop(t, GLOW(a));
      }
      g.fillStyle = q;
      g.fillRect(0, 0, 160, 160);
    });
    o("hall_light", 1640, 180, 380, 200, () => {
      const y = 330;
      g.scale(.5, .5);
      g.save();
      g.translate(380, y - 50);
      g.scale(1, .32);
      const q = g.createRadialGradient(0, 0, 20, 0, 0, 370);
      q.addColorStop(0, GLOW(.50));
      q.addColorStop(.5, GLOW(.20));
      q.addColorStop(1, GLOW(0));
      g.fillStyle = q;
      g.fillRect(-380, -380, 760, 760);
      g.restore();
      for (let i = 0; i < 7; i++) {
        const m = g.createLinearGradient(0, y - 96, 0, y - 6);
        m.addColorStop(0, GLOW(.95));
        m.addColorStop(1, GLOW(.45));
        g.fillStyle = m;
        g.fillRect(192 + i * 55.5, y - 96, 43, 90);
      }
      for (const x of [ 138, 622 ]) {
        g.fillStyle = GLOW(.95);
        g.beginPath();
        g.ellipse(x, y - 84, 11, 15, 0, 0, TAU);
        g.fill();
      }
    });
    /* thuyền buồm cánh dơi đứng xa */
    o("sail", 0, 1560, 420, 470, () => {
      const y = 420;
      const leaf = (x, top, w, lean) => {
        g.beginPath();
        g.moveTo(x, y - 40);
        g.quadraticCurveTo(x - w * .25, y - 190, x + lean, top);
        g.quadraticCurveTo(x + w * .95, top + 70, x + w, y - 74);
        g.quadraticCurveTo(x + w * .5, y - 34, x, y - 40);
        g.closePath();
        g.fillStyle = PAPER(1);
        g.fill();
        g.fillStyle = WASH(.62);
        g.fill();
        for (let i = 1; i < 6; i++) {
          const k = i / 6;
          brush(g, [ [ x + lean * k - w * .10 * Math.sin(k * 3), y - 40 - (y - 40 - top) * k ], [ x + w * (1.02 - .32 * k * k), y - 74 - (y - 100 - top) * k * .92 ] ], () => 3, LINE(.75), r);
        }
        brush(g, [ [ x, y - 34 ], [ x + lean, top - 14 ] ], () => 5, LINE(.95), r);
      };
      leaf(188, 40, 150, 26);
      leaf(92, 130, 84, 10);
      brush(g, [ [ 44, y - 40 ], [ 120, y - 4 ], [ 240, y + 2 ], [ 372, y - 44 ] ], t => 12 + 26 * Math.sin(Math.PI * t), LINE(1), r);
      brush(g, [ [ 50, y - 44 ], [ 210, y - 22 ], [ 370, y - 48 ] ], taper(6), PAPER(.6), r);
      g.fillStyle = GLOW(.95);
      g.fillRect(336, y - 66, 12, 16);
    });
    /* nhà nổi làng chài: mái rạ, sàn trên phao, cửa sổ sáng đèn */
    o("float_house", 440, 1560, 520, 330, () => {
      const y = 270;
      brush(g, [ [ 24, y ], [ 260, y + 6 ], [ 496, y - 2 ] ], () => 13, LINE(.95), r);
      for (let i = 0; i < 9; i++) {
        brush(g, [ [ 48 + i * 53, y + 2 ], [ 48 + i * 53, y + 26 ] ], () => 15, LINE(.7), r);
      }
      g.fillStyle = PAPER(1);
      g.fillRect(120, y - 104, 250, 100);
      g.fillStyle = WASH(.5);
      g.fillRect(120, y - 104, 250, 100);
      for (let i = 0; i < 11; i++) {
        brush(g, [ [ 124 + i * 24, y - 100 ], [ 124 + i * 24, y - 6 ] ], () => 3, LINE(.5), r);
      }
      g.fillStyle = GLOW(.95);
      g.fillRect(164, y - 78, 44, 40);
      g.fillRect(286, y - 78, 40, 72);
      g.beginPath();
      g.moveTo(78, y - 90);
      g.quadraticCurveTo(150, y - 122, 176, y - 188);
      g.lineTo(318, y - 194);
      g.quadraticCurveTo(346, y - 120, 416, y - 92);
      g.closePath();
      g.fillStyle = PAPER(1);
      g.fill();
      g.fillStyle = WASH(.95);
      g.fill();
      for (let i = 0; i < 26; i++) {
        const x = 176 + 142 * r();
        const e = 78 + 338 * ((x - 176) / 142);
        brush(g, [ [ x, y - 186 ], [ (x + e) / 2, y - 140 ], [ e, y - 90 ] ], taper(4.5), LINE(.55 + .4 * r()), r);
      }
      brush(g, [ [ 440, y ], [ 438, y - 130 ] ], () => 5, LINE(.85), r);
      brush(g, [ [ 440, y - 120 ], [ 404, y - 60 ], [ 392, y - 8 ] ], () => 2.5, LINE(.5), r);
      brush(g, [ [ 440, y - 120 ], [ 478, y - 56 ], [ 486, y - 6 ] ], () => 2.5, LINE(.5), r);
      g.beginPath();
      g.ellipse(438, y - 136, 9, 12, 0, 0, TAU);
      g.fillStyle = GLOW(1);
      g.fill();
    });
    /* bè tre: ông câu và con cốc */
    o("raft", 980, 1560, 560, 330, () => {
      const y = 268;
      for (let i = 0; i < 4; i++) {
        brush(g, [ [ 30 + i * 9, y - i * 6 ], [ 270, y + 10 - i * 6 ], [ 520 - i * 6, y - 12 - i * 6 ] ], () => 9, LINE(.95 - i * .13), r);
      }
      brush(g, [ [ 246, y - 12 ], [ 238, y - 66 ], [ 254, y - 104 ] ], t => 50 - 20 * t, LINE(.95), r);
      brush(g, [ [ 246, y - 16 ], [ 296, y - 30 ], [ 304, y - 6 ] ], () => 17, LINE(.9), r);
      brush(g, [ [ 254, y - 92 ], [ 292, y - 72 ], [ 322, y - 84 ] ], () => 9, LINE(.9), r);
      g.fillStyle = LINE(.95);
      g.beginPath();
      g.arc(258, y - 118, 14, 0, TAU);
      g.fill();
      g.beginPath();
      g.moveTo(212, y - 116);
      g.quadraticCurveTo(258, y - 104, 304, y - 116);
      g.lineTo(260, y - 156);
      g.closePath();
      g.fillStyle = WASH(.9);
      g.fill();
      brush(g, [ [ 212, y - 116 ], [ 258, y - 107 ], [ 304, y - 116 ] ], taper(5), LINE(1), r);
      brush(g, [ [ 318, y - 82 ], [ 400, y - 170 ], [ 494, y - 214 ] ], t => 5 - 3 * t, LINE(.9), r);
      brush(g, [ [ 494, y - 214 ], [ 500, y - 110 ], [ 498, y + 24 ] ], () => 1.6, LINE(.6), r);
      /* con cốc đứng đầu bè */
      brush(g, [ [ 108, y - 10 ], [ 100, y - 40 ], [ 112, y - 62 ] ], t => 26 - 14 * t, LINE(1), r);
      brush(g, [ [ 112, y - 58 ], [ 120, y - 84 ], [ 104, y - 92 ], [ 86, y - 86 ] ], t => 9 - 6 * t, LINE(1), r);
      /* đèn dầu treo cọc */
      brush(g, [ [ 60, y - 4 ], [ 58, y - 92 ], [ 40, y - 98 ] ], () => 4, LINE(.9), r);
      g.beginPath();
      g.ellipse(38, y - 82, 9, 13, 0, 0, TAU);
      g.fillStyle = GLOW(1);
      g.fill();
    });
    /* cây thông già vươn ngang vách */
    o("pine", 1560, 1560, 480, 480, () => {
      brush(g, [ [ 96, 470 ], [ 130, 380 ], [ 104, 300 ], [ 176, 220 ], [ 270, 176 ] ], t => 34 - 22 * t, LINE(.95), r);
      const arms = [ [ [ 116, 310 ], [ 60, 270 ], [ 20, 266 ] ], [ [ 150, 246 ], [ 260, 262 ], [ 360, 244 ] ], [ [ 220, 194 ], [ 320, 160 ], [ 430, 168 ] ], [ [ 200, 206 ], [ 190, 140 ], [ 240, 88 ] ] ];
      arms.forEach(q => brush(g, q, t => 13 - 9 * t, LINE(.9), r));
      [ [ 66, 250, 62 ], [ 270, 238, 74 ], [ 372, 226, 78 ], [ 340, 146, 74 ], [ 432, 150, 48 ], [ 250, 76, 84 ], [ 176, 128, 56 ], [ 20, 262, 30 ] ].forEach(([x, y, w]) => {
        g.save();
        g.translate(x, y);
        g.scale(1, .34);
        const q = g.createRadialGradient(0, 0, 2, 0, 0, w);
        q.addColorStop(0, WASH(.95, .85));
        q.addColorStop(1, WASH(.8, 0));
        g.fillStyle = q;
        g.fillRect(-w, -w, w * 2, w * 2);
        g.restore();
        for (let i = 0; i < w * 1.5; i++) {
          const a = (r() * 2 - 1) * w * .92;
          const b = y + 6 - Math.sqrt(1 - Math.pow(a / w, 2)) * w * .16 * r();
          const lean = a / w * 13;
          brush(g, [ [ x + a, b ], [ x + a + lean, b - 13 - 10 * r() ] ], taper(3.2), LINE(.6 + .4 * r(), .9), r);
        }
      });
    });
    /* khóm lau sậy ở bờ gần */
    o("reeds", 0, 2050, 430, 540, () => {
      for (let i = 0; i < 30; i++) {
        const x = 90 + 230 * r();
        const l = (x - 205) * .55 + 50 * r();
        const h = 190 + 300 * r();
        brush(g, [ [ x, 536 ], [ x + l * .3, 536 - h * .55 ], [ x + l, 536 - h ] ], t => 6.5 - 5 * t, LINE(.55 + .45 * r(), .92), r);
        if (i % 3 === 0) {
          for (let k = 0; k < 15; k++) {
            const t = k / 15;
            const px = x + l * (1 - .20 * t);
            const py = 536 - h * (1 - .17 * t);
            brush(g, [ [ px, py ], [ px + 15 + 9 * r(), py + 13 + 10 * r() ] ], taper(3.4), WASH(.85, .8), r);
          }
        } else {
          brush(g, [ [ x + l * .4, 536 - h * .6 ], [ x + l + 34, 536 - h * .72 ], [ x + l + 78, 536 - h * .48 ] ], taper(6), LINE(.6 + .3 * r(), .9), r);
        }
      }
    });
    /* con cò đứng một chân */
    o("egret", 440, 1900, 140, 146, () => {
      g.beginPath();
      g.moveTo(34, 84);
      g.quadraticCurveTo(64, 44, 100, 60);
      g.quadraticCurveTo(92, 92, 34, 84);
      g.fillStyle = PAPER(1);
      g.fill();
      brush(g, [ [ 24, 88 ], [ 60, 56 ], [ 98, 58 ] ], taper(5), LINE(.8), r);
      brush(g, [ [ 24, 88 ], [ 62, 90 ], [ 98, 66 ] ], taper(4), LINE(.7), r);
      brush(g, [ [ 96, 64 ], [ 112, 46 ], [ 98, 30 ], [ 106, 14 ] ], t => 9 - 4 * t, PAPER(1), r);
      brush(g, [ [ 98, 64 ], [ 115, 46 ], [ 101, 30 ], [ 108, 12 ] ], () => 2.4, LINE(.85), r);
      brush(g, [ [ 104, 14 ], [ 134, 22 ] ], t => 5 - 4 * t, LINE(.95), r);
      brush(g, [ [ 68, 88 ], [ 70, 142 ] ], () => 3, LINE(.95), r);
      brush(g, [ [ 74, 86 ], [ 86, 104 ], [ 72, 112 ] ], () => 2.6, LINE(.9), r);
    });
    /* đèn trời: chỉ có ánh sáng */
    o("sky_lantern", 600, 1900, 110, 146, () => {
      const halo = g.createRadialGradient(55, 80, 4, 55, 80, 55);
      halo.addColorStop(0, GLOW(.42));
      halo.addColorStop(1, GLOW(0));
      g.fillStyle = halo;
      g.fillRect(0, 0, 110, 146);
      const q = g.createLinearGradient(0, 40, 0, 104);
      q.addColorStop(0, GLOW(.42));
      q.addColorStop(1, GLOW(.98));
      g.fillStyle = q;
      g.beginPath();
      g.moveTo(40, 104);
      g.quadraticCurveTo(26, 60, 36, 48);
      g.quadraticCurveTo(55, 34, 74, 48);
      g.quadraticCurveTo(84, 60, 70, 104);
      g.closePath();
      g.fill();
    });
    /* mây cuộn nét mực: những xoáy tròn nối nhau, đuôi kéo dài, chân mây tan đi */
    const curlCloud = (w, h, curls, tails) => {
      curls.forEach(([ x, y, R, dir ]) => {
        const q = g.createRadialGradient(x, y, R * .2, x, y, R * 1.25);
        q.addColorStop(0, PAPER(.80));
        q.addColorStop(.75, PAPER(.55));
        q.addColorStop(1, PAPER(0));
        g.fillStyle = q;
        g.fillRect(x - R * 1.3, y - R * 1.3, R * 2.6, R * 2.6);
        const shade = g.createRadialGradient(x, y + R * .5, 0, x, y + R * .5, R);
        shade.addColorStop(0, WASH(.30, .30));
        shade.addColorStop(1, WASH(.30, 0));
        g.fillStyle = shade;
        g.fillRect(x - R, y - R * .5, R * 2, R * 2);
        const spiral = [];
        for (let i = 0; i <= 26; i++) {
          const t = i / 26;
          const a = -2.75 + t * 8.6;
          spiral.push([ x + dir * Math.cos(a) * R * (1 - .84 * t), y + Math.sin(a) * R * (1 - .84 * t) ]);
        }
        brush(g, spiral, t => 3 + 8 * Math.sin(Math.PI * Math.min(1, t * 1.15)), LINE(.78, .92), r);
      });
      tails.forEach(q => brush(g, q, taper(9), LINE(.66, .85), r));
      const fade = g.createLinearGradient(0, h * .55, 0, h);
      fade.addColorStop(0, "rgba(0,0,0,1)");
      fade.addColorStop(1, "rgba(0,0,0,.12)");
      g.globalCompositeOperation = "destination-in";
      g.fillStyle = fade;
      g.fillRect(0, 0, w, h);
      g.globalCompositeOperation = "source-over";
    };
    o("curl_cloud_a", 450, 2060, 900, 250, () => curlCloud(900, 250,
      [ [ 300, 150, 62, 1 ], [ 400, 104, 84, 1 ], [ 520, 128, 70, -1 ], [ 614, 164, 48, -1 ] ],
      [ [ [ 20, 206 ], [ 150, 196 ], [ 262, 206 ] ], [ [ 90, 180 ], [ 170, 172 ], [ 244, 178 ] ], [ [ 340, 214 ], [ 520, 222 ], [ 700, 208 ], [ 880, 214 ] ], [ [ 660, 186 ], [ 750, 178 ], [ 830, 188 ] ] ]));
    o("curl_cloud_b", 450, 2320, 760, 220, () => curlCloud(760, 220,
      [ [ 440, 104, 74, -1 ], [ 342, 136, 52, 1 ], [ 530, 146, 42, -1 ] ],
      [ [ [ 30, 184 ], [ 180, 170 ], [ 300, 182 ] ], [ [ 380, 188 ], [ 560, 194 ], [ 740, 180 ] ], [ [ 566, 168 ], [ 630, 160 ], [ 690, 168 ] ] ]));
    /* diều sáo nhìn chếch từ dưới lên: cánh lưỡi trăng nghiêng theo gió, đuôi bay về sau, sợi dây chùng xuống rồi mất dần */
    o("kite", 1370, 2060, 360, 500, () => {
      brush(g, [ [ 186, 136 ], [ 150, 270 ], [ 86, 392 ], [ 8, 492 ] ], t => 3.4 - 2 * t, LINE(.7, .55), r);
      [ [ [ 214, 176 ], [ 262, 206 ], [ 270, 262 ], [ 338, 300 ] ], [ [ 206, 182 ], [ 236, 232 ], [ 232, 292 ], [ 288, 350 ] ] ].forEach(q => brush(g, q, t => 13 - 10 * t, GLOW(.8), r));
      g.save();
      g.translate(186, 120);
      g.transform(.93, -.36, .30, .62, 0, 0);
      g.beginPath();
      g.moveTo(-166, 36);
      g.quadraticCurveTo(0, -128, 166, 36);
      g.quadraticCurveTo(0, -18, -166, 36);
      g.fillStyle = WASH(1, .95);
      g.fill();
      brush(g, [ [ -110, 10 ], [ 0, -20 ], [ 110, 10 ] ], taper(16), GLOW(.75), r);
      brush(g, [ [ -168, 37 ], [ -84, -30 ], [ 0, -48 ], [ 84, -30 ], [ 168, 37 ] ], taper(9), LINE(.95), r);
      brush(g, [ [ -168, 37 ], [ -80, 12 ], [ 0, 7 ], [ 80, 12 ], [ 168, 37 ] ], taper(6), LINE(.85), r);
      [ [ 32, -56 ], [ 22, -72 ] ].forEach(([ x, y ]) => brush(g, [ [ -x, y ], [ 0, y - 3 ], [ x, y ] ], () => 10, LINE(.95), r));
      brush(g, [ [ 0, -74 ], [ 0, 104 ] ], () => 6, LINE(.95), r);
      g.restore();
    });
    /* sao băng: đầu sáng, đuôi kéo về bên phải */
    o("shooting_star", 1740, 2060, 300, 44, () => {
      const q = g.createLinearGradient(8, 0, 296, 0);
      q.addColorStop(0, GLOW(1));
      q.addColorStop(.25, GLOW(.55));
      q.addColorStop(1, GLOW(0));
      g.fillStyle = q;
      g.beginPath();
      g.moveTo(8, 22);
      g.quadraticCurveTo(14, 15, 34, 18);
      g.lineTo(296, 22);
      g.lineTo(34, 26);
      g.quadraticCurveTo(14, 29, 8, 22);
      g.fill();
    });
    return sheet = c;
  }
  /* Ban đêm có đom đóm; ban ngày thì có cò và cá.
   o: lớp đang vẽ (biết chỗ của núi, biết đâu là đêm); s: trạng thái tranh. Trả về từng đốm sáng, đơn vị như tranh.js.
   Đom đóm quẩn quanh cây ở chân núi, dưới nước là chỗ soi của cùng những con ấy; không lên cao để không ra sau chữ. */
  const FIREFLY_SPOTS = [ [ .245, .17 ], [ -.40, .16 ], [ .42, .13 ], [ -.255, .12 ], [ .34, .06 ], [ -.19, .06 ], [ .19, .11 ], [ -.47, .08 ], [ .06, .045 ], [ .27, .23 ], [ -.33, .05 ] ];
  /* mây cuộn và diều sáo: [tên, chỗ đứng trong vòng trời, 0 tới 1, cao thấp trong khoảng trời dưới hàng nút, bề cao, tốc độ trôi, trôi theo máy quay, độ rõ] */
  const SKY_LIFE = [
    [ "curl_cloud_a", .06, .86, .078, .0030, .22, .85 ], [ "curl_cloud_b", .27, .72, .060, .0022, .16, .72 ], [ "curl_cloud_a", .50, 1.02, .084, .0036, .28, .95 ],
    [ "curl_cloud_b", .70, .84, .070, .0027, .22, .85 ], [ "curl_cloud_a", .88, .76, .072, .0032, .26, .90 ],
    [ "kite", .14, 1.00, .074, 0, .34, .85 ], [ "kite", .45, 1.06, .058, 0, .26, .75 ], [ "kite", .66, 1.02, .088, 0, .38, .90 ]
  ];
  /* trả về [tên, ngang, cao, bề cao, độ rõ, độ nghiêng] */
  function listSkyLife(s, t) {
    const c = s.camera;
    const span = s.aspect + 1.2;
    return SKY_LIFE.map(([ name, x0, up, h, speed, drift, alpha ], i) => {
      const isKite = name === "kite";
      const x = ((x0 * span + t * speed - c.x * drift) % span + span) % span - .6 + (isKite ? .014 * Math.sin(t * .31 + i) : 0);
      const y = c.horizon + s.storkHeight * up + (isKite ? .012 * Math.sin(t * .47 + i * 2) - h * .75 : -h * .5);
      /* mây bay ngang mặt trời, mặt trăng thì tan bớt; màn không có sen là màn nhiều chữ, trời để trống */
      const near = Math.hypot((x - s.aspect * s.discX) * .6, y + h * .5 - c.horizon - s.discY) - s.discRadius;
      const thin = isKite ? 1 : .72 * Math.max(.30, Math.min(1, near * 7));
      return [ name, x, y, h, s.lotus * thin * alpha * Math.max(0, Math.min(1, (x - s.clearLeft - (isKite ? .05 : .16)) * 5)), isKite ? .07 * Math.sin(t * .53 + i) : 0 ];
    }).filter(q => q[4] > .02);
  }
  /* đèn trời: [ngang, cao, bề cao, độ rõ]; chừa chỗ có chữ */
  function listSkyLanterns(s, t) {
    const c = s.camera;
    const L = [];
    for (let i = 0; i < 9; i++) {
      const u = (i * .618 + t * (.0042 + .0011 * (i % 3))) % 1;
      const depth = .45 + .55 * (i * .382 % 1);
      const span = s.aspect + .4;
      const x = ((i * .291 + .52) * span + .06 * Math.sin(t * .06 + i) + u * .22 - c.x * .30 * depth) % span;
      const at = (x + span) % span - .2;
      const alpha = Math.min(1, u * 7, (1 - u) * 3) * (.45 + .5 * depth) * Math.max(0, Math.min(1, (at - s.clearLeft) * 7));
      if (alpha > .02) {
        L.push([ at, c.horizon + .07 + u * (1 - c.horizon) * .60, .030 + .034 * depth, alpha ]);
      }
    }
    return L;
  }
  function listFireflies(o, s, t) {
    /* storkHeight > 1: màn dày chữ, không có con gì bay */
    if (s.storkHeight > 1) {
      return [];
    }
    const c = s.camera;
    const L = [];
    const H = s.startle;
    const since = H ? t - H.t0 : 99;
    const calm = since < 6 ? Math.min(1, since * 3) * Math.exp(-since * .6) : 0;
    const addOne = (i, x, d, m, size = 1) => {
      const a = i * 2.4;
      const dx = .016 * (Math.sin(t * .23 + a) + .6 * Math.sin(t * .51 + a * 1.7));
      const dy = .010 * (Math.sin(t * .31 + a * 2.1) + .5 * Math.sin(t * .67 + a));
      const shine = .14 + .86 * Math.pow(Math.max(0, Math.sin(t * (.95 + .45 * (i * .618 % 1)) + a * 3)), 1.5);
      for (const above of [ 1, 0 ]) {
        let X = x + dx;
        let Y = above ? c.horizon + Math.max(.012, d + dy) : c.horizon - Math.max(.012, (d + dy) * .5);
        let k = shine;
        if (!above && calm > .01) {
          const u = X - H.x;
          const v = Y - H.y;
          const r = Math.hypot(u, v) + .03;
          const g = calm * .10 * Math.exp(-r * 2.2);
          X += u / r * g;
          Y = Math.min(c.horizon - .010, Y + v / r * g * .5);
          k = Math.min(1, k + calm * Math.exp(-r * 3));
        }
        const alpha = k * m * o.nightAt(X, Y);
        if (alpha > .02) {
          L.push({ x: X, y: Y, h: (.044 + .020 * (i * .37 % 1)) * size, alpha });
        }
      }
    };
    let covered = 0;
    s.books.forEach((b, i) => {
      const v = o.placeBook(i);
      const m = s.bookAlpha[i] ?? 1;
      if (!v.tile || m < .02 || v.x < -.5 || v.x > o.aspect + .5) {
        return;
      }
      covered = Math.max(covered, m);
      /* đảo ở xa: vài con, nhỏ hơn, mỗi đảo một kiểu rải để không thành hàng lối */
      if (v.height < .30) {
        for (let j = 0; j < 2 + i % 2; j++) {
          const [ x, d ] = FIREFLY_SPOTS[(i * 4 + j * 3) % FIREFLY_SPOTS.length];
          addOne(i * 11 + j, v.x + x * v.height * 1.7, (.03 + d * 1.6) * v.height + .012 * ((i * 3 + j * 5) % 4), m, .62);
        }
        return;
      }
      (b.chapterCount >= 5 ? FIREFLY_SPOTS.slice(0, Math.min(11, Math.round(7 * v.height / .42))) : b.chapterCount ? FIREFLY_SPOTS.filter(q => q[0] < 0) : [ [ -.22, .11 ], [ -.16, .05 ], [ .24, .09 ] ]).forEach(([x, d], j) => addOne(i * 11 + j, v.x + x * v.height, d * v.height, m));
    });
    /* màn không có núi của sách: ở hai bên bờ */
    if (covered < 1) {
      [ .07, .15, .22, .78, .87, .95 ].forEach((x, j) => addOne(60 + j, x * o.aspect, .022 + .020 * (j * 7 % 4), 1 - covered));
    }
    /* vài con lạc ra giữa vịnh, gần người xem */
    if (s.lotus > .02) {
      for (let i = 0; i < 9; i++) {
        const x = ((i * .618 + .13) % 1) * o.aspect - c.x * .16 + .05 * Math.sin(t * .11 + i * 2.3);
        const y = c.horizon * (.30 + .85 * (i * .382 % 1)) + .02 * Math.sin(t * .19 + i);
        const alpha = s.lotus * o.nightAt(x, y) * Math.max(0, Math.min(1, (x - .80) * 5)) * (.10 + .75 * Math.pow(Math.max(0, Math.sin(t * (.8 + .1 * i) + i * 2.1)), 1.5));
        if (alpha > .02) {
          L.push({ x, y, h: .034 + .022 * (i * .37 % 1), alpha });
        }
      }
    }
    if (s.lotus > .02) {
      [ [ .045, .31 ], [ .115, .235 ], [ .28, .125 ], [ .37, .09 ] ].forEach(([x, y], j) => {
        const alpha = s.lotus * o.nightAt(x, y) * (.08 + .92 * Math.pow(Math.max(0, Math.sin(t * (1 + .2 * j) + j * 1.9)), 1.5));
        if (alpha > .02) {
          L.push({ x: x + .014 * Math.sin(t * .27 + j * 2), y: y + .010 * Math.sin(t * .39 + j), h: .056, alpha });
        }
      });
    }
    return L;
  }
  /* Một vật thành ảnh nhỏ có sẵn màu, để đặt vào chữ và nút (không cần WebGL). Cùng công thức màu với landscape_painter.js */
  function drawColoredProp(name, night, height) {
    const v = PROPS[name] || (drawPropSheet(), PROPS[name]);
    const t = drawPropSheet();
    const W = Math.round(height * v.ratio);
    const [c, g] = makeCanvas(W, height);
    g.imageSmoothingQuality = "high";
    g.drawImage(t, v.u0 * t.width, v.v0 * t.height, (v.u1 - v.u0) * t.width, (v.v1 - v.v0) * t.height, 0, 0, W, height);
    const image = g.getImageData(0, 0, W, height);
    colorizeMaterial(image.data, night);
    g.putImageData(image, 0, 0);
    return c;
  }
  /* vẽ một lần rồi nhớ: dòng sông vẽ lại nhiều lần, mỗi hình mất khoảng 20 ms làm cảnh mở sách khựng */
  const propUrls = new Map();
  function propImageUrl(name, night, height) {
    const key = [ name, Boolean(night), height ].join();
    if (!propUrls.has(key)) {
      propUrls.set(key, drawColoredProp(name, night, height).toDataURL());
    }
    return propUrls.get(key);
  }
  /* lên màu một mảng điểm ảnh chất liệu: ngày là mực nho, đêm là then vàng */
  function colorizeMaterial(d, night) {
    const G = [ .914, .905, .868 ];
    const RED = [ .700, .150, .105 ];
    const BLACK = [ .046, .033, .030 ];
    const LACQUER = [ .300, .082, .040 ];
    const GOLD = [ .905, .690, .330 ];
    const A = [ 1.62, 1.40, 1.22 ];
    const B = [ 3.1, 2.8, 2.5 ];
    const L = [ 1, .58, .22 ];
    for (let i = 0; i < d.length; i += 4) {
      if (!d[i + 3]) {
        continue;
      }
      const r = d[i] / 255;
      const n = d[i + 1] / 255;
      const b = d[i + 2] / 255;
      for (let k = 0; k < 3; k++) {
        let q;
        if (night) {
          q = BLACK[k] * 1.25 + (LACQUER[k] - BLACK[k] * 1.25) * Math.min(1, r * 1.05);
          q += (GOLD[k] * 1.0 - q) * Math.min(1, n * .95);
          q += L[k] * b * 1.05;
        } else {
          q = G[k] * Math.exp(-(r * A[k] + n * B[k]));
          q += (RED[k] - q) * Math.min(1, b * .9);
        }
        d[i + k] = Math.min(255, q * 255);
      }
    }
  }
  /* Vật chưa có thì chỉ còn nét phác. inked (0 đến 1): phần đã lên mực, loang từ trái sang phải */
  function sketchImageUrl(name, night, height, inked = 0) {
    const t = drawPropSheet();
    const v = PROPS[name];
    const W = Math.round(height * v.ratio);
    const [c, g] = makeCanvas(W, height);
    g.imageSmoothingQuality = "high";
    g.drawImage(t, v.u0 * t.width, v.v0 * t.height, (v.u1 - v.u0) * t.width, (v.v1 - v.v0) * t.height, 0, 0, W, height);
    const image = g.getImageData(0, 0, W, height);
    const d = image.data;
    const n = new Float32Array(W * height);
    const r = seededRandom(5);
    const bodyPoint = Array.from({ length: 24 }, () => r());
    const knot = (a, b) => bodyPoint[(a * 7 + b * 13) % 24];
    for (let i = 0; i < n.length; i++) {
      n[i] = d[i * 4 + 3] / 255 * (.55 + .45 * d[i * 4 + 1] / 255) * (1 - .9 * (d[i * 4 + 2] > 40 && d[i * 4 + 1] < 90 && d[i * 4] < 90 ? 1 - d[i * 4 + 3] / 255 : 0));
    }
    const o = new Uint8ClampedArray(d.length);
    for (let y = 1; y < height - 1; y++) {
      for (let x = 1; x < W - 1; x++) {
        const i = y * W + x;
        const k = i * 4;
        const l = Math.min(1, Math.hypot(n[i + 1] - n[i - 1], n[i + W] - n[i - W]) * 1.5);
        const dry = .55 + .45 * Math.sin(x * .11 + knot(y / 19 | 0, x / 23 | 0) * 9 + y * .07);
        const m = inked > 0 ? Math.max(0, Math.min(1, (inked * 1.12 - .06 - x / W + (knot(x / 9 | 0, y / 7 | 0) - .5) * .05) * 14)) : 0;
        const a = l * (.35 + .65 * dry) * .8;
        o[k] = d[k] * m;
        o[k + 1] = d[k + 1] * m + 200 * (1 - m);
        o[k + 2] = d[k + 2] * m;
        o[k + 3] = d[k + 3] * m + 255 * a * (1 - m);
      }
    }
    d.set(o);
    colorizeMaterial(d, night);
    g.putImageData(image, 0, 0);
    return c.toDataURL();
  }
  /* ---------- Trăng vỏ trứng: ghép từ mảnh vụn như tranh sơn mài, mặt trơn không hình ---------- */
  function drawMoon(S = 512) {
    const [c, g] = makeCanvas(S, S);
    const image = g.createImageData(S, S);
    const d = image.data;
    const N = 34;
    const r = seededRandom(1511);
    const px = [];
    const py = [];
    const tones = [];
    for (let i = 0; i < N * N; i++) {
      px.push(r());
      py.push(r());
      tones.push(r());
    }
    for (let y = 0; y < S; y++) {
      for (let x = 0; x < S; x++) {
        const o = (y * S + x) * 4;
        const nx = x / S * 2 - 1;
        const ny = y / S * 2 - 1;
        const q = Math.hypot(nx, ny);
        if (q > 1.02) {
          continue;
        }
        const gx = x / S * N;
        const gy = y / S * N;
        const ix = gx | 0;
        const iy = gy | 0;
        let f1 = 9;
        let f2 = 9;
        let id = 0;
        for (let j = -1; j <= 1; j++) {
          for (let i = -1; i <= 1; i++) {
            const k = (iy + j + N) % N * N + (ix + i + N) % N;
            const e = Math.hypot(ix + i + px[k] - gx, iy + j + py[k] - gy);
            if (e < f1) {
              f2 = f1;
              f1 = e;
              id = k;
            } else if (e < f2) {
              f2 = e;
            }
          }
        }
        let k = .93 + .12 * tones[id];
        k *= 1 - .17 * Math.pow(q, 4) - .05 * (nx + ny);
        const knot = Math.max(0, Math.min(1, (f2 - f1) * 8));
        k *= .80 + .20 * knot;
        d[o] = 252 * k;
        d[o + 1] = 239 * k;
        d[o + 2] = 205 * k;
        d[o + 3] = 255;
      }
    }
    g.putImageData(image, 0, 0);
    return c;
  }
  /* Dải núi xa với con thuyền về bến, rất nhạt, đặt ở cuối tờ giấy: đã tới hết trang. Nền Giấy dó là mực loãng, nền Sơn mài là nét vàng.
     Cả hình mất khoảng 40 đến 70 ms, nên vẽ từng phần, mỗi phần một lúc trình duyệt rảnh. */
  const whenIdle = () => new Promise(done => requestIdleCallback(done));
  const footUrls = {};
  async function footSceneUrl(night) {
    if (footUrls[night]) {
      return footUrls[night];
    }
    await whenIdle();
    const boat = drawColoredProp("boat", night, 72);
    const W = 1240;
    const H = 180;
    const shore = 142;
    const [c, g] = makeCanvas(W, H);
    const r = seededRandom(19);
    const ink = night ? "214,164,84" : "38,66,66";
    for (const [count, tall, strength] of [ [ 13, 124, .10 ], [ 10, 84, .15 ], [ 9, 40, .20 ] ]) {
      await whenIdle();
      const peaks = Array.from({ length: count }, (_, i) => ({ x: (i + .2 + .7 * r()) / count * W, w: 20 + tall * .28 + 22 * r(), h: tall * (.42 + .58 * r()), lean: .5 * (r() - .5) }));
      const ridge = x => Math.max(...peaks.map(p => {
        const t = (x - p.x) / p.w;
        const u = t + p.lean * Math.max(0, 1 - t * t);
        return p.h * Math.max(0, 1 - Math.pow(Math.abs(u), 2.1));
      })) + 1.6 * Math.sin(x * .19) + 1.1 * Math.sin(x * .43 + count);
      g.beginPath();
      g.moveTo(0, shore);
      for (let x = 0; x <= W; x += 2) {
        g.lineTo(x, shore - Math.max(0, ridge(x)));
      }
      g.lineTo(W, shore);
      const wash = g.createLinearGradient(0, shore - tall, 0, shore);
      wash.addColorStop(0, `rgba(${ink},${night ? strength * .6 : strength})`);
      wash.addColorStop(1, `rgba(${ink},0)`);
      g.fillStyle = wash;
      g.fill();
      if (night) {
        g.strokeStyle = `rgba(${ink},${strength * 1.3})`;
        g.lineWidth = 1;
        g.stroke();
      }
    }
    g.lineWidth = 1;
    for (let i = 0; i < 26; i++) {
      const x = W * (.12 + .86 * r());
      const w = 24 + 110 * r();
      g.strokeStyle = `rgba(${ink},${.10 + .12 * r()})`;
      const y = Math.round(shore + 3 + 30 * r()) + .5;
      g.beginPath();
      g.moveTo(x - w / 2, y);
      g.lineTo(x + w / 2, y);
      g.stroke();
    }
    await whenIdle();
    g.globalAlpha = night ? .55 : .42;
    g.imageSmoothingQuality = "high";
    g.drawImage(boat, W * .70, shore - 26, boat.width / 2, 36);
    g.globalAlpha = 1;
    g.globalCompositeOperation = "destination-in";
    const edge = g.createLinearGradient(0, 0, W, 0);
    edge.addColorStop(0, "rgba(0,0,0,0)");
    edge.addColorStop(.55, "#000");
    g.fillStyle = edge;
    g.fillRect(0, 0, W, H);
    return footUrls[night] = c.toDataURL();
  }
  window.LandscapeProps = {
    footSceneUrl,
    listFireflies,
    listSkyLife, listSkyLanterns,
    drawDrum,
    drawPropSheet,
    drawMoon,
    propImageUrl,
    drawColoredProp,
    sketchImageUrl,
    PROPS
  };
})();
