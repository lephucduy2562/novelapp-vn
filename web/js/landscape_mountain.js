/* ==========================================================================
   landscape_mountain.js — Tranh "Non nước": bày núi đá vôi theo số liệu của sách
   layoutBookPeaks tính mỗi cuốn có những ngọn nào, cao thấp ra sao; buildRock dựng
   tám khối đá 3D mẫu. Hai lớp vẽ (landscape_painter.js, landscape_still.js) cùng
   lấy các khối mẫu ấy kéo giãn, xoay rồi xếp thành đảo.
   Sách dùng để vẽ: {id, seed, chapterCount, plannedCount, actCount, setupDone,
   pending, offset, slot}. slot là chỗ đứng trong dãy, không ghi thì theo thứ tự. setupDone chỉ có ở sách đang thiết lập (0 đến 6 phần đã xong);
   pending là "" / "waiting" / "error"; offset đẩy núi ra trước hay lùi ra sau.
   ========================================================================== */
(function() {
  "use strict";
  const VERTEX_GLSL = `#version 300 es
in vec2 a;
out vec2 uv;
void main() {
  uv = a*.5+.5;
  gl_Position = vec4(a, 0, 1);
}
`;
  /* Tấm nhiễu dùng lại mỗi khung hình (rẻ hơn tính nhiễu trực tiếp): 4 loại nhiễu lặp được */
  const NOISE_TILE_GLSL = `#version 300 es
precision highp float;
precision highp int;
in vec2 uv;
out vec4 o;
uint mixBits(uint x) {
  x ^= x>>16;
  x *= 0x7feb352dU;
  x ^= x>>15;
  x *= 0x846ca68bU;
  x ^= x>>16;
  return x;
}
float hashTile(vec2 p, float P) {
  p = mod(floor(p), P);
  return float(mixBits(uint(p.x)*1597334677U ^ mixBits(uint(p.y)*3812015801U+uint(P))))/4294967295.0;
}
float noiseTile(vec2 p, float P) {
  vec2 i = floor(p), f = fract(p);
  f = f*f*(3.-2.*f);
  return mix(mix(hashTile(i, P), hashTile(i+vec2(1, 0), P), f.x), mix(hashTile(i+vec2(0, 1), P), hashTile(i+vec2(1, 1), P), f.x), f.y);
}
float fractalTile(vec2 u, float P) {
  float a = .5, s = 0.;
  for(int i = 0;i<6;i++) {
    s += a*noiseTile(u*P, P);
    P *= 2.;
    a *= .5;
  }
  return s/.985;
}
void main() {
  /* sợi giấy dó */
  float fiber = 0.;
  for(int i = 0;i<3;i++) {
    float P = 8.+float(i)*6.;
    vec2 w = vec2(fractalTile(uv+float(i)*.31, 5.), fractalTile(uv.yx+float(i)*.17, 5.))-.5;
    float r = abs(noiseTile((uv+w*.35)*P, P)-.5);
    fiber += (1.-smoothstep(0., .018, r))*smoothstep(.45, .75, fractalTile(uv+.7*float(i), 6.));
  }
  o = vec4(fractalTile(uv, 4.), fractalTile(uv+.37, 8.), hashTile(uv*512., 512.), clamp(fiber, 0., 1.));
}
`;
  /* ---------- Bày các ngọn của một cuốn sách ---------- */
  function seededRandom(a) {
    return function() {
      a |= 0;
      a = a + 0x6D2B79F5 | 0;
      let t = Math.imul(a ^ a >>> 15, 1 | a);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }
  /* Hòn núi của một cuốn sách. Tính ở một chỗ để Tủ sách, Bắt đầu và dải tranh ra cùng một hòn.
     written: số chương có chữ; planned: số chương dự kiến; act: hồi đang ở; setupDone: số phần thiết lập đã xong */
  function mountainOf({ id, written = 0, planned = 0, act = 0, setupDone, pending = "" }) {
    return {
      id: `book-${id}`, seed: 71 + id * 37, chapterCount: written, plannedCount: Math.max(written, planned || 1),
      actCount: written ? Math.max(1, act || 1) : 0, setupDone, pending, offset: 0
    };
  }
  /* cuốn sách tiếp theo, mới chỉ là nét phác */
  const nextBookMountain = () => ({ id: "next-book", seed: 3, chapterCount: 0, plannedCount: 1, actCount: 0, pending: "", offset: .02 });
  /* sách → danh sách ngọn. Số ngọn = số hồi; độ cao theo số chương; phần chưa viết là nét phác. */
  function layoutBookPeaks(b) {
    const r = seededRandom(b.seed);
    const N = [];
    /* 0..1 */
    const growth = Math.min(1, Math.log(1 + b.chapterCount) / Math.log(1 + 220));
    /* tỉ lệ ngang/cao của tấm hình */
    const A = 1.5;
    const middle = A / 2;
    if (b.chapterCount === 0) {
      /* sách đang thiết lập: mực lên theo số phần đã xong */
      const sketch = b.setupDone ? 1 + b.setupDone / 6 : 1;
      const ink0 = b.setupDone ? .9 : 0;
      N.push({ x: middle - .02, w: .12, h: .42, y: .055, ink: ink0 || .55, sketch, d: .75, z: 0 });
      N.push({ x: middle + .19, w: .075, h: .25, y: .050, ink: ink0 || .5, sketch, d: .6, z: 1 });
      N.push({ x: middle - .17, w: .05, h: .13, y: .045, ink: .75, sketch: 0, d: .5, z: 2 });
      N.push({ x: middle - .09, w: .030, h: .060, y: .038, ink: .85, sketch: 0, d: .3, z: 3 });
    } else {
      /* mỗi hồi là một ngọn lớn, đi kèm một ngọn phụ sát sườn */
      const actCount = Math.max(1, Math.min(8, b.actCount));
      const H = .44 + .47 * growth;
      const side = r() < .5 ? 1 : -1;
      const offsets = [ 0, .19, -.20, .36, -.37, .50, -.52, .10 ];
      for (let i = 0; i < actCount; i++) {
        const x = middle + side * offsets[i] * (.80 + .25 * growth) + (r() - .5) * .03;
        const distance = Math.abs(offsets[i]);
        const h = H * (i === 0 ? 1 : (.90 - distance * 1.02) * (.80 + .34 * r()));
        const w = (.070 + .045 * r()) * (.9 + .3 * growth) * (i === 0 ? 1.25 : 1);
        N.push({
          x,
          w,
          h,
          y: .05 + .02 * r(),
          ink: .70 + .30 * (1 - distance),
          sketch: 0,
          act: i + 1,
          d: .35 + .6 * r(),
          z: i === 0 ? 5 : (i % 2 ? 3 : 6) + r()
        });
        N.push({
          sideOf: i + 1,
          x: x + (r() < .5 ? -1 : 1) * w * (.95 + .4 * r()),
          w: w * (.45 + .3 * r()),
          h: h * (.42 + .30 * r()),
          y: .045,
          ink: .8,
          sketch: 0,
          d: .3 + .6 * r(),
          z: (i === 0 ? 5.5 : i % 2 ? 3.5 : 6.5) + r()
        });
      }
      if (b.chapterCount < b.plannedCount) {
        N.push({
          x: middle - side * (actCount % 2 ? -.30 : .27) * (1 + .5 * growth),
          w: .085,
          h: H * .70,
          y: .06,
          ink: .5,
          sketch: 1,
          d: .7,
          z: 0
        });
      }
      const rockCount = 2 + Math.round(2 * growth);
      for (let i = 0; i < rockCount && N.length < 20; i++) {
        N.push({
          x: middle + (r() - .5) * (.62 + .5 * growth),
          w: .022 + .03 * r(),
          h: .045 + .06 * r(),
          y: .030 + .012 * r(),
          ink: 1,
          sketch: 0,
          d: .2 + .5 * r(),
          z: 9 + r()
        });
      }
    }
    N.sort((a, c) => a.z - c.z);
    return { peaks: N, aspect: A };
  }
  /* những số liệu làm hòn núi đổi hình; khác đi thì phải vẽ lại */
  const bookSignature = b => [ b.seed, b.chapterCount, b.chapterCount < b.plannedCount, b.actCount, b.setupDone ?? "" ].join("-");
  /* ngọn cao nhất đã viết: đỉnh ở độ cao top, tâm ở topX, so với tấm hình cao bằng 1 */
  function findSummit(peaks, chapterCount) {
    const highest = peaks.reduce((a, n) => n.sketch && chapterCount ? a : n.y + n.h > a.y + a.h ? n : a, { y: 0, h: 0 });
    return { highest, top: highest.y + highest.h, topX: highest.x };
  }
  /* đỉnh núi của cuốn sách, biết được cả khi tấm hình chưa vẽ hay còn theo số liệu cũ */
  function summitOf(b, tile) {
    return tile?.signature === bookSignature(b) ? tile.top : findSummit(layoutBookPeaks(b).peaks, b.chapterCount).top;
  }
  /* ---------- Khối đá 3D: vài khối mẫu dựng sẵn, mỗi ngọn núi là một khối mẫu kéo giãn và xoay đi ---------- */
  const ROCK_SIDES = 128;
  const ROCK_RINGS = 88;
  const ROCK_SHAPES = 8;
  function hash3(x, y, z) {
    let h = Math.imul(x, 0x5bd1e995) ^ Math.imul(y, 0x27d4eb2d) ^ Math.imul(z, 0x165667b1);
    h = Math.imul(h ^ h >>> 15, 0x2c1b3c6d);
    h = Math.imul(h ^ h >>> 12, 0x297a2d39);
    return ((h ^ h >>> 15) >>> 0) / 4294967296;
  }
  function noise3(x, y, z) {
    const X = Math.floor(x);
    const Y = Math.floor(y);
    const Z = Math.floor(z);
    const ease = t => t * t * (3 - 2 * t);
    const u = ease(x - X);
    const v = ease(y - Y);
    const w = ease(z - Z);
    const row = (j, k) => hash3(X, Y + j, Z + k) * (1 - u) + hash3(X + 1, Y + j, Z + k) * u;
    return (row(0, 0) * (1 - v) + row(1, 0) * v) * (1 - w) + (row(0, 1) * (1 - v) + row(1, 1) * v) * w;
  }
  function fractal3d(x, y, z, octaves) {
    let sum = 0;
    let a = .5;
    let total = 0;
    for (let i = 0; i < octaves; i++) {
      sum += a * noise3(x, y, z);
      total += a;
      x = x * 2.03 + 7.1;
      y = y * 2.03 + 3.7;
      z = z * 2.03 + 5.3;
      a *= .5;
    }
    return sum / total;
  }
  const step01 = (a, b, x) => {
    const t = Math.max(0, Math.min(1, (x - a) / (b - a)));
    return t * t * (3 - 2 * t);
  };
  /* Một khối mẫu: bán kính chân 1, cao 1. Vách dựng đứng, sườn có múi, có bậc, chân bị nước ăn lõm như núi ở vịnh.
     Mỗi đỉnh có tám số: chỗ đứng, hướng mặt đá, góc quanh thân, độ khuất. */
  function buildRock(shape) {
    const seed = 11.3 + shape * 17.7;
    const power = [ 2.2, 3.0, 4.2, 5.6, 2.6, 3.6, 7.0, 1.7 ][shape];
    const S = ROCK_SIDES + 1;
    const R = ROCK_RINGS + 1;
    const at = new Float32Array(S * R * 3);
    const hollow = new Float32Array(S * R);
    for (let j = 0; j < R; j++) {
      const t = j / ROCK_RINGS;
      const y = 1 - Math.pow(1 - t, 1.55);
      const body = Math.pow(Math.max(0, 1 - Math.pow(y, power)), .56);
      const foot = 1 + .34 * Math.pow(1 - y, 5) - .20 * Math.exp(-Math.pow((y - .012) / .016, 2));
      const leanX = (fractal3d(y * 1.7 + seed, seed, 1.5, 2) - .5) * .85 * step01(0, .6, y);
      const leanZ = (fractal3d(y * 1.7, seed + 9, 4.5, 2) - .5) * .6 * step01(0, .6, y);
      for (let i = 0; i < S; i++) {
        const a = i % ROCK_SIDES / ROCK_SIDES * Math.PI * 2;
        const cx = Math.cos(a);
        const cz = Math.sin(a);
        const big = fractal3d(cx * 1.15 + seed, y * 2.1, cz * 1.15 + seed, 3) - .5;
        const warp = fractal3d(cx * 1.6 + seed, y * 3.2 + 4, cz * 1.6, 2) - .5;
        const rib = 1 - Math.abs(noise3(cx * 3.1 + seed + warp * 2.2, y * 1.5 + warp, cz * 3.1 + 3) * 2 - 1);
        const rib2 = 1 - Math.abs(noise3(cx * 7.3 + seed + warp * 4, y * 3.6, cz * 7.3 + 8) * 2 - 1);
        const shelfAt = y * 6.5 + warp * 2.4;
        const ledge = step01(.15, .85, shelfAt - Math.floor(shelfAt)) - .5;
        const fine = fractal3d(cx * 9 + seed, y * 21, cz * 9, 3) - .5;
        const tuft = Math.max(0, noise3(cx * 13 + seed, y * 46, cz * 13) - .45) * step01(.35, .8, y + big);
        const dent = .15 * (rib - .55) + .05 * (rib2 - .5) - .06 * ledge * step01(.03, .2, y) + .06 * fine;
        const r = body * foot * Math.max(.2, 1 + 1.0 * big + dent) + tuft * .05;
        const k = (j * S + i) * 3;
        at[k] = cx * r + leanX;
        at[k + 1] = y * (1 + (big + fine * .5) * .10 * step01(.55, 1, y)) + tuft * .020 * step01(.7, 1, y) - .012;
        at[k + 2] = cz * r + leanZ;
        hollow[j * S + i] = Math.max(0, Math.min(1, .5 + dent * 3.2));
      }
    }
    const data = new Float32Array(S * R * 8);
    const p = (i, j) => {
      const k = (Math.max(0, Math.min(R - 1, j)) * S + (i + ROCK_SIDES) % ROCK_SIDES) * 3;
      return [ at[k], at[k + 1] * 3.4, at[k + 2] ];
    };
    for (let j = 0; j < R; j++) {
      for (let i = 0; i < S; i++) {
        const [e, w, n, s] = [ p(i + 1, j), p(i - 1, j), p(i, j + 1), p(i, j - 1) ];
        const u = [ e[0] - w[0], e[1] - w[1], e[2] - w[2] ];
        const v = [ n[0] - s[0], n[1] - s[1], n[2] - s[2] ];
        let c = [ v[1] * u[2] - v[2] * u[1], v[2] * u[0] - v[0] * u[2], v[0] * u[1] - v[1] * u[0] ];
        const l = Math.hypot(...c);
        c = l > 1e-7 ? c.map(q => q / l) : [ 0, 1, 0 ];
        const k = j * S + i;
        data.set([ at[k * 3], at[k * 3 + 1], at[k * 3 + 2], ...c, i / ROCK_SIDES, hollow[k] ], k * 8);
      }
    }
    return data;
  }
  /* cách nối các đỉnh thành mặt; step 2 là bản thưa cho núi xa và bóng nước */
  function rockFaces(step) {
    const S = ROCK_SIDES + 1;
    const faces = [];
    for (let j = 0; j < ROCK_RINGS; j += step) {
      for (let i = 0; i < ROCK_SIDES; i += step) {
        const a = j * S + i;
        const b = a + step;
        const c = a + step * S;
        const d = c + step;
        faces.push(a, c, b, b, c, d);
      }
    }
    return new Uint16Array(faces);
  }
  window.LandscapeMountain = {
    VERTEX_GLSL,
    NOISE_TILE_GLSL,
    mountainOf,
    nextBookMountain,
    layoutBookPeaks,
    seededRandom,
    bookSignature,
    findSummit,
    summitOf,
    ROCK_SHAPES,
    buildRock,
    rockFaces
  };
})();
