/* ==========================================================================
   landscape_painter.js — Tranh "Vào vịnh": lớp vẽ bằng card đồ họa (WebGL)
   Một vùng vịnh núi đá vôi có chiều sâu thật. Mỗi khung hình đi qua bốn lượt:
     1. bóng nước: cảnh lật ngược, vẽ nhỏ và thưa hơn
     2. cảnh: núi xa, dải sương, đảo của từng cuốn sách, cây và đình trên bờ
     3. ghép: trời, mặt nước soi bóng, mép nước lúc lặn, cửa hang trống đồng
     4. các vật nhỏ (thuyền, cò, hoa đăng, sen, đom đóm)
   Đơn vị màn hình: bề cao khung hình là 1, gốc ở góc dưới bên trái.
   Trong vịnh: x sang phải, y lên cao (mặt nước là 0), z đi xa dần; cuốn đang xem đứng
   ở z = 0, zoom = 1 thì một đơn vị trong vịnh bằng một đơn vị trên màn hình.
   LandscapeStill (landscape_still.js) có cùng tên hàm và trạng thái: thêm gì ở
   đây thì xem lại bên ấy.
   ========================================================================== */
(function() {
  "use strict";
  const {VERTEX_GLSL, NOISE_TILE_GLSL, ROCK_SHAPES, buildRock, rockFaces, seededRandom, layoutBookPeaks, bookSignature, findSummit, summitOf} = window.LandscapeMountain;
  /* máy quay đứng cách cuốn đang xem bấy nhiêu khi zoom = 1; nhỏ hơn thì phối cảnh gắt hơn */
  const EYE_DISTANCE = 1.4;
  /* núi xa đi theo máy quay chậm hơn khi tới gần một cuốn */
  const FAR_DOLLY = .30;

  /* Bảng màu của vịnh. uNight: 0 là bình minh, 1 là đêm trăng */
  const COLOR_GLSL = `
/* Lúc đổi nền, mỗi điểm trên màn thuộc về ngày hay đêm tùy nó nằm bên nào của đường ngày đêm.
   uTurnLine: hướng của đường ấy, vệt loang lúc mở, vệt loang lúc khép. uTurnPlace: tâm quay, khoảng cách từ tâm tới mặt trời, từ .5 trở lên là đang đổi */
uniform float uBaseNight;
uniform vec4 uTurnLine, uTurnPlace;
float uNight = 0.;
float turnEdge(vec2 P) {
  vec2 q = P-uTurnPlace.xy;
  float f = max(dot(q, uTurnLine.xy), length(q+uTurnLine.xy*uTurnPlace.z)-uTurnLine.z);
  return min(f, uTurnLine.w-length(q-uTurnLine.xy*uTurnPlace.z))+(textureLod(uNoise, P*.8+.13, 0.).r-.5)*.045;
}
void setNight(vec2 P) {
  uNight = uBaseNight;
  if(uTurnPlace.w>.25 && turnEdge(P)<0.) uNight = 1.-uBaseNight;
}
const vec3 RED = vec3(.745, .165, .105), GOLD = vec3(.945, .720, .345), EGGSHELL = vec3(.965, .910, .780);
const vec3 BLACK = vec3(.020, .024, .028), LACQUER = vec3(.330, .075, .035);
/* trời ở độ cao h trên mép nước: 0 sát nước, 1 đỉnh khung hình */
vec3 skyColor(float h) {
  /* giấy dó: chân trời hơi ấm, lên cao ngả lam nhạt như mực pha loãng */
  vec3 day = mix(vec3(.955, .880, .800), vec3(.945, .925, .875), smoothstep(0., .26, h));
  day = mix(day, vec3(.875, .905, .885), smoothstep(.22, .66, h));
  day = mix(day, vec3(.715, .800, .805), smoothstep(.55, 1.2, h));
  vec3 night = mix(vec3(.330, .255, .165), vec3(.125, .205, .205), smoothstep(-.02, .22, h));
  night = mix(night, vec3(.055, .125, .150), smoothstep(.15, .58, h));
  night = mix(night, vec3(.026, .056, .088), smoothstep(.50, 1.15, h));
  return mix(day, night, uNight);
}
/* màu sương ở xa: núi càng xa càng tan vào màu này */
vec3 hazeColor(float h) {
  vec3 day = mix(vec3(.945, .905, .845), vec3(.880, .900, .880), smoothstep(.0, .42, h));
  vec3 night = mix(vec3(.190, .215, .190), vec3(.075, .155, .175), smoothstep(-.02, .30, h));
  return mix(day, night, uNight);
}
/* vật nhỏ lưu chất liệu chứ không lưu màu: r mảng loang, g nét, b son hoặc đèn */
vec3 inkDay(vec3 m, vec3 ground) {
  vec3 c = ground*exp(-(m.r*vec3(1.75, 1.20, 1.02)+m.g*vec3(3.2, 2.5, 2.1)));
  return mix(c, RED, min(m.b*.9, 1.));
}
vec3 goldNight(vec3 m, float glint) {
  vec3 c = mix(vec3(.030, .042, .045), LACQUER*.8, min(m.r*1.05, 1.));
  c += GOLD*.10*m.r*glint;
  c = mix(c, GOLD*(.50+.75*glint), min(m.g*.95, 1.));
  return c+vec3(1., .58, .22)*m.b*1.05;
}
`;

  /* ---- đặt một điểm trong vịnh lên màn hình. uFlip = -1 là bóng dưới nước ---- */
  const PROJECT_GLSL = `
uniform vec4 uEye;   /* x, độ cao mắt, khoảng cách tới z = 0, tiêu cự */
uniform vec3 uFrame; /* tỉ lệ khung, chỗ đứng của tâm nhìn, mép nước */
uniform float uFlip;
vec4 project(vec3 w) {
  float d = w.z+uEye.z;
  float x = uFrame.x*uFrame.y*d+(w.x-uEye.x)*uEye.w, y = uFrame.z*d+(w.y*uFlip-uEye.y)*uEye.w;
  return vec4(x/uFrame.x*2.-d, y*2.-d, (d*40.05-4.)/39.95, d);
}
`;

  /* núi vẽ nhỏ hơn màn một chút rồi phóng lên: viền vẫn mịn, máy nhẹ hẳn */
  const SCENE_SCALE = .85;
  const ROCK_VERTEX = `#version 300 es
in vec3 aPoint;
in vec3 aFace;
in vec2 aSkin;
uniform vec3 uPlace, uSize;
uniform vec2 uTurn;
out vec3 vPoint, vFace;
out vec2 vSkin;
out float vHollow;
${PROJECT_GLSL}
void main() {
  vec3 p = aPoint*uSize, n = aFace/uSize;
  p.xz = vec2(p.x*uTurn.x-p.z*uTurn.y, p.x*uTurn.y+p.z*uTurn.x);
  n.xz = vec2(n.x*uTurn.x-n.z*uTurn.y, n.x*uTurn.y+n.z*uTurn.x);
  vPoint = p+uPlace;
  vFace = n;
  vSkin = vec2(aSkin.x, aPoint.y);
  vHollow = aSkin.y;
  gl_Position = project(vPoint);
}
`;
  const ROCK_FRAGMENT = `#version 300 es
precision highp float;
in vec3 vPoint, vFace;
in vec2 vSkin;
in float vHollow;
out vec4 o;
uniform sampler2D uNoise;
uniform vec4 uEye;
uniform vec3 uFrame, uSize, uLight, uLook;  /* uLook: hạt giống, độ rõ, phần còn là nét phác (0 đến 2) */
uniform vec4 uDisc;
uniform float uFlip, uHaze, uRise, uTime, uDetail, uMelt, uFoot;
uniform vec2 uPointer, uScreen;
${COLOR_GLSL}
float n1(vec2 p) {
  return texture(uNoise, p).r;
}
void main() {
  if(vPoint.y<0.) discard;
  setNight(gl_FragCoord.xy/uScreen*vec2(uFrame.x, 1.));
  float seed = uLook.x, far = vPoint.z+uEye.z, tall = uSize.y;
  vec3 N = normalize(vFace), V = normalize(vec3(uEye.x-vPoint.x, uEye.y-vPoint.y, -uEye.z-vPoint.z));
  /* thớ đá: chạy dọc vách, mau theo cỡ thật của ngọn núi */
  float n = 1.+floor(uSize.x*12.);
  vec2 k = vec2(vSkin.x*n, vPoint.y*2.6)+seed*.37;
  vec4 a1 = texture(uNoise, k*vec2(1., .35)), a2 = texture(uNoise, k*vec2(3., 1.1)+.31), a3 = texture(uNoise, k*vec2(6., 4.5)+.7);
  float t = vPoint.y/tall, rim = 1.-max(dot(N, V), 0.);
  /* núi thủy mặc: đỉnh đậm, xuống chân thì mực cạn dần rồi để trắng giấy */
  float key = smoothstep(.34, .82, dot(N, uLight)*.5+.5+(a1.r-.5)*.30);
  float wash = smoothstep(-.02, .85, t+(a1.g-.5)*.34);
  /* nét bút chạy dọc vách, cong theo thớ, chỗ đậm chỗ xước */
  float bend = (a1.r-.5)*.085;
  float s1 = texture(uNoise, vec2(vSkin.x*n*1.7+bend, vPoint.y*.62)+seed*.21).r, s2 = texture(uNoise, vec2(vSkin.x*n*4.+bend*2.2, vPoint.y*1.5)+seed*.43).g;
  float dry = smoothstep(.30, .62, a3.r*.6+a2.g*.4);
  float strokes = max(smoothstep(.060, .010, abs(s1-.5))*.95, smoothstep(.045, .008, abs(s2-.5))*.62)*dry;
  strokes *= mix(.40, 1., smoothstep(.75, .25, key));
  float crease = smoothstep(.46, .22, vHollow+(a2.r-.5)*.24), outline = smoothstep(.72, .93, rim+(a3.g-.5)*.26);
  /* chấm rêu trên gờ và đỉnh */
  float leafMask = smoothstep(.16, .52, N.y+(a1.g-.5)*.9+.16*smoothstep(.5, 1., t))*smoothstep(.02, .09, vPoint.y);
  float dots = leafMask*smoothstep(.545, .60, texture(uNoise, k*vec2(6., 8.)+.17).g);
  vec2 at = gl_FragCoord.xy/uScreen;
  at.x *= uFrame.x;
  vec2 toDisc = uDisc.xy-at;
  float near = exp(-length(toDisc)*1.5);
  float back = pow(rim, 2.4)*clamp(dot(normalize(N.xy+1e-4), normalize(toDisc+1e-4))*.6+.55, 0., 1.)*(.35+1.1*near);
  vec3 col;
  float glint = 0.;
  if(uNight<.5) {
    float ink = .06+wash*(.22+1.18*(1.-key))*(.62+.76*a2.r);
    ink += (strokes*1.05+crease*.60)*mix(.25, 1., wash)*mix(.55, 1., uDetail)+outline*.55*mix(.35, 1., wash)*dry;
    ink += dots*.85;
    col = vec3(.945, .935, .895)*exp(-ink*vec3(1.52, 1.24, 1.12));
    /* phủ rất mỏng: xanh lục ở sườn thoải, son đất ở chân */
    col = mix(col, col*vec3(.74, .97, .86), leafMask*.62);
    col = mix(col, col*vec3(1.03, .93, .82), smoothstep(.40, .05, t)*.55);
    col += vec3(.30, .17, .09)*back*.55;
  } else {
    glint = .30+.70*pow(.5+.5*cos(6.283*(a1.r*2.4+dot(uPointer*vec2(uFrame.x, 1.)-at, vec2(1.1, .7)))), 2.);
    /* đêm trăng: thân núi xanh thẫm, ánh trăng loang nửa vách, nét bút là vàng nhũ */
    col = mix(vec3(.030, .078, .096), vec3(.170, .300, .315), key*(.55+.45*a2.r)*mix(.55, 1., wash));
    col = mix(col, col*vec3(.75, 1.12, 1.0)+vec3(.0, .018, .014), leafMask*.7);
    vec3 gold = mix(vec3(.500, .310, .120), GOLD*1.06, clamp(key*.65+glint*.55, 0., 1.));
    float line = clamp(strokes*(.52+.48*key)+outline*.80*dry+dots*.46*(.35+key)+smoothstep(.70, .88, key*.72+a2.r*.42)*.12, 0., 1.);
    col = mix(col, gold, line*mix(.25, 1., wash)*mix(.35, 1., uDetail));
    col += EGGSHELL*vec3(.80, .94, 1.)*back*.62;
  }
  /* sương: càng xa càng tan, chân núi tan trước */
  float high = (at.y-uFrame.z)*uFlip;
  float drift = n1(vec2(vPoint.x*.22+uTime*.006, vPoint.y*.9+seed));
  float haze = clamp(uHaze+(.74*exp(-vPoint.y/(.055+.062*far))*(.35+1.1*drift))*(.35+uHaze), 0., 1.);
  col = mix(col, hazeColor(high), haze);
  float alpha = uLook.y;
  /* chưa viết: chỉ còn nét phác. Từ 1 tới 2 là mực lên dần từ chân núi */
  float sketch = uLook.z;
  if(sketch>1.) sketch = smoothstep(-.07, .05, t-(sketch-1.)*1.08+(a1.r-.5)*.34);
  if(sketch>0.) {
    float ink1 = smoothstep(.50, .80, rim+(a3.g-.5)*.22)*smoothstep(.18, .42, a1.g+.1);
    float ink2 = max(strokes*.8, crease*.5)*(.35+.65*a3.g);
    float strokes = clamp(max(ink1, ink2*.80), 0., 1.);
    vec3 pen = mix(vec3(.070, .170, .235), GOLD, uNight);
    float veil = .30+.42*smoothstep(.05, .75, t);
    float sa = max(strokes*.92, veil)*(1.-.55*haze);
    col = mix(col, mix(mix(vec3(.950, .940, .905), vec3(.060, .125, .140), uNight), pen, max(strokes, .22*(1.-key))), sketch);
    alpha *= mix(1., sa*smoothstep(0., .06, vPoint.y), sketch);
  }
  /* núi xa tan đi quanh mặt trời, mặt trăng, để vật sáng luôn trọn hình */
  alpha *= 1.-uMelt*(1.-smoothstep(uDisc.z*1.02, uDisc.z*1.9, length(toDisc)));
  alpha *= mix(1., smoothstep(.02, .30, t+(a1.r-.5)*.25), uFoot);
  if(uRise != 0.) {
    float edge = mix(-.20, 1.25, abs(uRise)), f = t+(a1.r-.5)*.42;
    if(uRise>0.?f>edge:f<edge) discard;
    col += mix(vec3(-.35, -.25, -.18), GOLD*1.2, uNight)*smoothstep(.07, 0., abs(f-edge))*step(uRise, .999);
  }
  o = vec4(max(col, 0.)*alpha, alpha);
}
`;
  /* tấm phẳng dựng đứng trong vịnh: dải sương, cây, đình */
  const CARD_VERTEX = `#version 300 es
in vec2 a;
uniform vec3 uPlace;
uniform vec2 uSize;
uniform vec4 uTileRect;
out vec2 uv, vAt;
out vec3 vPoint;
${PROJECT_GLSL}
void main() {
  vec2 k = a*.5+.5;
  uv = mix(uTileRect.xy, uTileRect.zw, k);
  vAt = k;
  vPoint = uPlace+vec3((k.x-.5)*uSize.x, k.y*uSize.y, 0.);
  gl_Position = project(vPoint);
}
`;
  const CARD_FRAGMENT = `#version 300 es
precision highp float;
in vec2 uv, vAt;
in vec3 vPoint;
out vec4 o;
uniform sampler2D uTile, uNoise;
uniform vec4 uAmount;  /* độ rõ, sương phủ, loại: 0 là vật, 1 là dải sương */
uniform float uTime;
uniform vec2 uCell;
${COLOR_GLSL}
void main() {
  setNight(gl_FragCoord.xy*uCell);
  if(uAmount.z>.5) {
    float n = texture(uNoise, vec2(vPoint.x*.17+uTime*.0055+uAmount.w, vAt.y*.42+uAmount.w)).r*.62+texture(uNoise, vec2(vPoint.x*.40-uTime*.008, vAt.y*.9+uAmount.w)).r*.38;
    float ends = smoothstep(0., .18, vAt.x)*smoothstep(1., .82, vAt.x);
    float f = smoothstep(.36, .74, n+.22*(1.-vAt.y)-.10)*exp(-vAt.y*2.1)*smoothstep(1., .55, vAt.y)*ends*uAmount.x;
    o = vec4(mix(hazeColor(.04)*1.02, hazeColor(.10)*1.25+vec3(.02, .035, .04), uNight)*f, f);
    return;
  }
  vec4 c = texture(uTile, uv);
  if(c.a<.02) discard;
  vec3 m = c.rgb/c.a;
  float glint = .55+.45*cos(6.283*texture(uNoise, uv*2.).r*2.);
  vec3 day = inkDay(m, vec3(.84, .89, .82)), night = goldNight(m, glint);
  float w = c.a*uAmount.x;
  o = vec4(mix(mix(day, night, uNight), hazeColor(.06), uAmount.y)*w, w);
}
`;

  const COMPOSE_GLSL = `#version 300 es
precision highp float;
in vec2 uv;
out vec4 o;
uniform sampler2D uScene, uReflection, uNoise, uDrum, uMoonDisc;
uniform float uAspect, uHorizon, uTime, uReveal, uMist, uTravel, uDiscFront, uCalm;
uniform vec2 uPointer, uWind;
uniform vec4 uUpperBase, uLowerBase, uRipple[4], uDrumPlace, uCave;
uniform vec3 uDrumMix;
vec4 uUpper, uLower;
${COLOR_GLSL}
#define TAU 6.2831853
/* mặt trống tại tọa độ q (bán kính 1), các vành quay lệch nhau */
vec4 drumFace(vec2 q, float spin) {
  float r = length(q);
  float a = atan(q.y, q.x);
  float w = (r<.398?-.10:(r<.565?.55:(r<.709?-.18:(r<.847?.34:-.07))))*spin;
  vec2 k = r*vec2(cos(a+w), sin(a+w));
  float m = (1.-smoothstep(.985, 1., r));
  vec2 dx = dFdx(q)*.5, dy = dFdy(q)*.5;
  float v = textureGrad(uDrum, k*.5*.985+.5, dx, dy).r*m;
  float g = textureLod(uDrum, k*.5*.985+.5, 4.5).r*m;
  return vec4(v, g, r, a);
}
vec3 bronze(vec4 d, float angle) {
  float sh = .5+.5*cos(d.w*2.-angle);
  sh = pow(sh, 3.);
  float sh2 = pow(.5+.5*cos(d.w*2.+angle*.6+1.9), 6.);
  vec3 ground = mix(vec3(.055, .070, .058), vec3(.24, .180, .085), sh*.7+sh2*.5)*(1.-.35*d.z);
  vec3 line = mix(vec3(.62, .41, .165), vec3(1., .86, .53), clamp(sh+sh2*.7, 0., 1.));
  return ground+line*d.x*1.02+vec3(.55, .33, .10)*d.y*.30;
}
float noiseAt(vec2 p) {
  return texture(uNoise, p).r;
}
/* mặt trời son và mặt trăng vỏ trứng. q: tọa độ tính từ tâm, bán kính 1; w: độ rõ */
vec3 paintSun(vec3 c, vec2 q, float w) {
  float r = length(q)+(noiseAt(q*.17+.37)-.5)*mix(.030, .018, uDiscFront), l = texture(uNoise, q*.10+.4).r, x = max(r-1., 0.);
  c += vec3(.90, .34, .18)*(exp(-x*2.6)*.16+exp(-x*.55)*.07)*w*(1.-uDiscFront*.6);
  vec3 body = mix(vec3(.880, .270, .170), RED, smoothstep(-.9, .75, -q.y+.35*(l-.5)));
  body = mix(body, RED*mix(1.08, .86, smoothstep(.55, 1., r)), uDiscFront);
  return mix(c, body, (1.-smoothstep(.978, 1.012, r))*w);
}
vec3 paintMoon(vec3 c, vec2 q, float w) {
  float r = length(q), x = max(r-1., 0.);
  c += (vec3(.46, .50, .42)*exp(-x*1.5)*.50+vec3(.16, .22, .21)*exp(-x*.34)*.52)*w;
  if(r>1.03) return c;
  /* ở màn đăng nhập trăng rất lớn, vân vỏ trứng dịu đi cho dễ đọc chữ */
  vec2 k = q*.5*.985+.5;
  vec3 shell = mix(texture(uMoonDisc, k).rgb, textureLod(uMoonDisc, k, 5.).rgb, uDiscFront*.72);
  return mix(c, shell*(.95+.10*cos(q.x*2.+uPointer.x*3.)), (1.-smoothstep(.975, 1.005, r))*w);
}
/* mây: những dải dài trôi ngang, sáng ở mép gần mặt trời; ban đêm là vàng lá dát mỏng */
vec3 clouds(vec3 c, vec2 P, float h) {
  vec2 q = vec2(P.x*.34+uWind.x*.35-uTime*.0016, h*1.55);
  float bend = noiseAt(q*vec2(.7, .5)+.2)-.5;
  float n = noiseAt(q+vec2(bend*.30, bend*.42))*.60+noiseAt(q*vec2(2.1, 3.4)+.4+bend*.3)*.40;
  /* chỗ có chữ thì trời quang: mây chỉ còn rất mờ */
  float calm = mix(.16, 1., smoothstep(uCalm-.04, uCalm+.30, P.x));
  float band = smoothstep(.10, .26, h)*(1.-smoothstep(mix(.62, .50, uNight), mix(1.15, .78, uNight), h))*calm;
  float body = smoothstep(.505, .66, n)*band;
  float sunny = exp(-length((P-uUpper.xy)*vec2(1., 1.3))*1.7);
  float edge = smoothstep(.50, .53, n)*(1.-smoothstep(.53, .585, n))*band;
  vec3 day = mix(c, mix(vec3(.975, .965, .935), vec3(.985, .915, .850), sunny), body*.60)-vec3(.10, .085, .075)*edge*(.55-.4*sunny);
  /* từng mảnh vàng lá xé tay: rìa lởm chởm, chỗ dày chỗ mỏng */
  vec4 f1 = texture(uNoise, P*vec2(2.1, 5.2)+uWind.x*.4), f2 = texture(uNoise, P*vec2(5.6, 12.)+.3);
  float leaf = smoothstep(.40, .47, f1.g*.55+f2.r*.45)*(.55+.75*f2.g), dust = step(.955, texture(uNoise, floor(P*vec2(300., 330.))/512.+.003).b);
  float shine = .45+.55*pow(.5+.5*cos(TAU*(f1.r*1.6+dot(uPointer-P, vec2(.55, .35)))), 2.);
  vec3 night = mix(c, vec3(.120, .215, .225), body*.62);
  night = mix(night, mix(vec3(.52, .27, .08), GOLD*1.08, clamp(shine*.7+sunny*.6, 0., 1.)), edge*leaf*(.30+.55*sunny));
  night += GOLD*body*dust*(.16+.50*sunny);
  return mix(day, night, uNight);
}
vec3 paintSky(vec2 P, float h, float detail) {
  vec3 c = skyColor(h);
  vec2 q = (P-uUpper.xy)/max(uUpper.z, .001);
  if(uNight<.5) {
    /* tia nắng xòe từ mặt trời */
    float a = atan(q.y, q.x), rays = noiseAt(vec2(a*.42+uTime*.0014, .13))*.6+noiseAt(vec2(a*1.3-uTime*.002, .57))*.4;
    float d = length(P-uUpper.xy);
    c += vec3(1., .70, .44)*smoothstep(.42, .72, rays)*exp(-d*1.75)*.07*uUpper.w;
    c += vec3(1., .46, .26)*exp(-d*3.2)*.09*uUpper.w;
    /* thớ giấy dó */
    c -= vec3(.050, .046, .040)*smoothstep(.030, .004, abs(noiseAt(P*vec2(.9, 1.3)+.37)-.5))*smoothstep(.45, .65, noiseAt(P*3.1));
  } else {
    float stars = texture(uNoise, floor(P*210.)/512.+.003).b;
    float milky = smoothstep(.44, .74, noiseAt(vec2(P.x*.5+P.y*.6, P.y*.9-P.x*.35)));
    c += vec3(.050, .062, .070)*milky*smoothstep(.2, .7, h);
    c += mix(GOLD, vec3(.85, .95, 1.), fract(stars*77.))*step(.9915-.006*milky, stars)*(.18+.82*step(.72, fract(stars*913.+uTime*.05)))*smoothstep(.12, .5, h)*detail;
    c += vec3(.13, .20, .19)*exp(-length(P-uUpper.xy)*1.6)*uUpper.w;
  }
  return clouds(c, P, h);
}
/* Lòng hang: bảy lớp vòm đá lùi dần vào sâu, máy quay đi tới thì từng lớp lướt qua hai bên.
   exitR: cửa ra bên kia rộng tới đâu; glow: ánh sáng hắt lên mép từng lớp */
vec3 caveWall(vec2 m, float exitR, vec3 glow) {
  float er = length(m*vec2(1.12, m.y>0. ? .86 : 1.25));
  vec2 dir = m/max(length(m), 1e-4);
  vec3 c = vec3(.010, .014, .016)+glow*exp(-max(er-exitR, 0.)/max(exitR, .02)*7.)*.42*step(.001, exitR);
  float walk = uCave.y*1.15, whole = floor(walk);
  for(int i = 6; i>=0; i--) {
    float d = float(i)+1.-(walk-whole), id = float(i)+whole;
    float R = max(.36/(.24+d*.42), exitR*(1.+.09*d));
    vec2 seat = vec2(id*.371, id*.217);
    float jag = (noiseAt(dir*.21+seat)-.5)*.62+(noiseAt(dir*.74+seat.yx)-.5)*.34+(noiseAt(dir*2.3+seat)-.5)*.12;
    float edge = R*(1.+jag), on = smoothstep(edge-.0035, edge+.0035, er);
    if(on<=0.) continue;
    vec2 g = m/R*.24+seat;
    float n1 = noiseAt(g), n2 = noiseAt(g*3.1+.2);
    float slope = (n1-noiseAt(g-dir*.022))*7.+(n2-noiseAt(g*3.1+.2-dir*.030))*3.2;
    float facing = smoothstep(-.35, .75, slope), into = max(er-edge, 0.)/R;
    vec3 stone = mix(vec3(.040, .052, .056), mix(vec3(.300, .270, .215), vec3(.330, .240, .110), uNight), facing);
    float reach = mix(.30, 1., clamp(d/4.5, 0., 1.));
    vec3 layer = stone*(.10+glow*exp(-into*3.0)*2.7*reach)+glow*exp(-into*46.)*.34*reach;
    c = mix(c, layer, on);
  }
  return c;
}
void main() {
  vec2 P = vec2(uv.x*uAspect, uv.y);
  float grain = texture(uNoise, P*2.0).b;
  /* ---- đang đổi nền: mặt trời và mặt trăng cùng quay quanh mép nước, mỗi bên theo vật sáng của mình ---- */
  setNight(P);
  uUpper = uUpperBase;
  uLower = uLowerBase;
  bool turning = uTurnPlace.w>.25;
  if(turning) {
    uUpper.xy = uTurnPlace.xy+uTurnLine.xy*uTurnPlace.z*(uNight == uBaseNight?1.:-1.);
    uLower.w = 0.;
  }
  vec2 S = P;
  float scale = max(1.-uHorizon, .36), h = (S.y-uHorizon)/scale, depth = uHorizon-S.y;
  vec3 col;
  float pattern = 0., patternGlow = 0.;
  if(depth<=0.) {
    /* ================= TRỜI ================= */
    col = paintSky(S, h, 1.);
    if(uDiscFront<1. && !turning) {
      vec2 q = (S-uUpper.xy)/uUpper.z;
      col = uNight<.5?paintSun(col, q, uUpper.w*(1.-uDiscFront)):paintMoon(col, q, uUpper.w*(1.-uDiscFront));
    }
  } else {
    /* ================= NƯỚC ================= */
    float Z = .085/(depth+.010), X = (S.x-uAspect*.5)*Z*2.4+uWind.x*3.;
    float run = Z*.55+uTravel;
    vec2 w1 = texture(uNoise, vec2(X*.13+uTime*.009, run*.60-uTime*.020)).rg, w2 = texture(uNoise, vec2(X*.38-uTime*.015, run*1.9-uTime*.034)).rg;
    vec2 w3 = texture(uNoise, vec2(X*1.05+uTime*.022, run*5.2+uTime*.03)).rg;
    vec2 sway = (w1-.5)*1.25+(w2-.5)*.80+(w3-.5)*.35;
    /* sóng loang từ chỗ bấm, và vành hoa văn trống đồng */
    for(int i = 0;i<4;i++) {
      vec4 s = uRipple[i];
      if(s.w == 0.) continue;
      vec2 q = (S-s.xy)*vec2(1., 3.1);
      float r = length(q), age = s.z;
      if(s.w<0.) {
        float f = r-age*.30;
        float b = sin(f*62.)*exp(-f*f*240.)*exp(-age*1.25);
        sway += normalize(q+1e-4)*b*1.5;
        pattern += max(b, 0.)*.45;
      } else {
        float R = .12+1.25*(1.-exp(-age*1.05));
        vec4 d = drumFace(q/R, age*1.5);
        float fade = smoothstep(0., .18, age)*(1.-smoothstep(.80, 1.65, age))*s.w;
        float wave = exp(-pow((r-R)*9., 2.));
        sway += normalize(q+1e-4)*wave*.7*fade;
        pattern += d.x*fade*(.75+.9*exp(-pow((d.z-fract(age*.8)*1.1)*4., 2.)));
        patternGlow += (d.y*.55+wave*.22)*fade;
      }
    }
    vec2 Q = vec2(S.x+sway.x*(.004+.085*depth), S.y-abs(sway.y)*(.006+.11*depth)+sway.y*.02*depth);
    float mirror = uHorizon-Q.y;
    vec3 sky = skyColor(mirror/scale*1.05);
    sky = mix(sky, sky*1.05+mix(vec3(.05, .03, .02), GOLD*.05, uNight), smoothstep(.45, .7, w1.x));
    vec4 g = texture(uReflection, vec2(Q.x/uAspect, clamp(Q.y, 0., uHorizon)));
    vec3 seen = g.rgb+sky*(1.-g.a);
    vec3 deep = mix(mix(vec3(.165, .310, .315), vec3(.045, .130, .150), smoothstep(.03, .42, depth)), mix(vec3(.045, .110, .120), vec3(.020, .060, .076), smoothstep(.03, .46, depth)), uNight);
    deep += mix(vec3(.010, .060, .055), vec3(.004, .016, .016), uNight)*smoothstep(.45, .75, w1.y);
    float skim = mix(.13, .93, exp(-depth*mix(8.5, 7.0, uNight)))*(1.-.30*smoothstep(.42, .75, w2.y)*smoothstep(0., .1, depth));
    col = mix(deep, seen, skim);
    /* bóng của vật sáng dưới nước là vật sáng của thế giới bên kia */
    vec2 V = mix(S, Q, .12)+vec2(.0008*sin(S.y*330.+uTime*1.7)+.0005*sin(S.y*177.-uTime*1.1), 0.), q = (V-uLower.xy)/uLower.z;
    float w = uLower.w*(1.-g.a*.65*skim)*(1.-uDiscFront);
    vec3 disc = uNight<.5?paintMoon(col, q, w):paintSun(col, q, w);
    float bars = .78+.22*smoothstep(.42, .60, w2.x);
    col = mix(col, disc, mix(bars, 1., smoothstep(.99, 1.2, length(q))));
    /* đường sáng của vật trên trời đổ dài trên sóng */
    float path = exp(-pow((S.x-uUpper.x)*(3.2+9.*exp(-depth*9.)), 2.));
    float spark = smoothstep(.555, .66, w2.x*.55+w3.y*.45);
    col += mix(vec3(.62, .46, .36), GOLD*1.05, uNight)*path*spark*1.05*exp(-depth*7.5)*smoothstep(0., .02, depth)*uUpper.w;
    col += mix(vec3(.95, .80, .66), GOLD*.55, uNight)*smoothstep(.600, .66, w3.x*.5+w2.y*.5)*.20*exp(-depth*5.)*smoothstep(0., .03, depth);
    /* khảm trai trong nước gần của nền đêm */
    if(uNight>.5) {
      vec4 vm = texture(uNoise, vec2(X*1.3, run*5.5));
      float shard = smoothstep(.55, .63, vm.g)*smoothstep(.60, .67, w2.y*.6+w1.x*.4)*smoothstep(.06, .2, depth);
      col += (.55+.45*cos(TAU*(vm.r*3.1+dot(uPointer-S, vec2(.7, .5))+vec3(.02, .36, .62))))*shard*.20;
    }
    col = mix(col, mix(vec3(1., .93, .76), GOLD*1.05, uNight), min(pattern*.80, .92));
    col += vec3(.75, .46, .17)*patternGlow*.60;
    col += mix(vec3(.24, .16, .10), GOLD*.30, uNight)*exp(-depth*300.);
  }
  if(turning) {
    vec2 q = (S-uUpper.xy)/uUpper.z;
    col = uNight<.5?paintSun(col, q, uUpper.w*(1.-uDiscFront)):paintMoon(col, q, uUpper.w*(1.-uDiscFront));
  }
  /* ---- núi, sương và cây ---- */
  vec4 s = texture(uScene, vec2(S.x/uAspect, uv.y));
  if(uReveal<1.) s *= smoothstep(0., .30, uReveal*1.32-noiseAt(P*.7+.2)*.62-noiseAt(P*2.5)*.38+.02);
  col = s.rgb+col*(1.-s.a);
  /* ---- sương sát mặt nước, dày lên khi có chuyện dở dang ---- */
  {
    float yb = S.y-uHorizon;
    float f1 = noiseAt(vec2(S.x*.30+uWind.x-uTime*.0042, S.y*1.1)), f2 = noiseAt(vec2(S.x*.7+uWind.x*1.6+uTime*.0060, S.y*2.4+.3));
    float shore = smoothstep(-.050-.04*f1, .010, yb)*exp(-max(yb, 0.)*mix(20., 9., clamp(uMist-1., 0., 1.)));
    float bank = smoothstep(.46, .74, f1*.62+f2*.38)*smoothstep(-.02, .10, yb)*(1.-smoothstep(.30, .62, yb))*clamp(uMist-.7, 0., 1.6);
    float fog = clamp(shore*(.16+.66*f1)*uMist+bank*.62, 0., .96);
    vec3 fogDay = vec3(.950, .925, .880), fogNight = mix(vec3(.150, .205, .200), vec3(.34, .28, .17), f2*.5);
    col = mix(col, mix(fogDay, fogNight, uNight), fog);
  }
  /* ---- cánh cửa đăng nhập: mặt trời hay mặt trăng mọc nửa trên mép nước, nửa dưới là bóng của chính nó lay động trong nước ---- */
  if(uDiscFront>0.) {
    vec4 d = depth<=0.||turning?uUpper:uLower;
    vec2 q = (P-d.xy)/d.z;
    float w = d.w*uDiscFront;
    if(depth<=0.) {
      col = uNight<.5?paintSun(col, q, w):paintMoon(col, q, w);
    } else {
      float down = depth/d.z;
      float wave = noiseAt(vec2(P.x*.22+uTime*.006, depth*3.4-uTime*.030))-.5, fine = noiseAt(vec2(P.x*.16-uTime*.008, depth*17.+uTime*.045))-.5;
      q = vec2(q.x+(wave*.16+fine*.34)*smoothstep(0., 1.1, down), -q.y);
      float r = length(q), soft = .012+.035*down;
      float body = 1.-smoothstep(1.-soft, 1.+soft*.6, r+(wave*.08+fine*.30)*down);
      float gaps = 1.-smoothstep(.02, .14, fine)*smoothstep(.35, 1., down)*.70;
      vec3 seen = uNight<.5?paintSun(col, q*.96, 1.)*vec3(.80, .74, .74):paintMoon(col, q*.96, 1.)*vec3(.86, .98, 1.);
      col += (uNight<.5?vec3(.30, .09, .05):vec3(.12, .17, .17))*exp(-max(r-1., 0.)*3.)*(1.-body)*.35*w;
      col = mix(col, seen, body*gaps*w*mix(mix(.94, .62, down), mix(.40, .20, down), uNight));
    }
  }
  /* đường ngày đêm: một sợi vàng mảnh, hai bên hửng sáng. Lúc đường ấy dựng đứng thì hai vầng sáng hiện trọn ở hai bên */
  if(turning) {
    vec2 q = (P-uUpper.xy)/uUpper.z;
    float front = uUpper.w*(1.-uDiscFront)*(1.-smoothstep(.35, .80, abs(uTurnLine.y)));
    col = uNight<.5?paintSun(col, q, front):paintMoon(col, q, front);
    float f = abs(turnEdge(P)), bright = (uTurnPlace.w-.5)*2.;
    col += mix(vec3(1., .74, .42), GOLD, uNight)*(exp(-f*60.)*.34+exp(-f*11.)*.10)*bright;
    col = mix(col, vec3(1., .86, .56), smoothstep(.0045, .0010, f)*.85*bright);
  }
  /* ================= CỬA HANG VÀ TRỐNG ĐỒNG, LÚC MỞ SÁCH ================= */
  if(uDrumMix.x>0.) {
    vec2 q = (P-uDrumPlace.xy)/uDrumPlace.z;
    float r = length(q), a = atan(q.y, q.x);
    /* miệng hang: vòm cao, mép đá nham nhở */
    vec2 m = P-uDrumPlace.xy;
    float ma = atan(m.y, m.x*1.12), mr = length(m*vec2(1.12, m.y>0.?.86:1.25));
    float jag = (noiseAt(vec2(ma*.48, .21))-.5)*.62+(noiseAt(vec2(ma*1.75, .63))-.5)*.30;
    float mouth = uDrumMix.z*(1.+jag);
    float inCave = 1.-smoothstep(-.012, .012, mr-mouth);
    if(inCave>0.) {
      /* cửa ra: bên ngoài là vịnh của cuốn sách */
      float exitR = uCave.x*(1.+jag*.75), dawn = smoothstep(0., .05, uCave.x);
      float day = 1.-smoothstep(-.006, .006, mr-exitR);
      vec3 light = mix(vec3(1.05, .86, .68), vec3(.66, .78, .74), uNight);
      vec3 cave = caveWall(m, uCave.x, mix(vec3(.95, .58, .24)*uCave.z, light, dawn));
      vec3 through = mix(cave, col, day);
      /* mặt trống: hé ra từ ngôi sao ở giữa rồi mở toang */
      float petal = .5+.5*cos(a*14.);
      float hole = uDrumPlace.w*mix(1.+.95*pow(petal, 3.), 1., smoothstep(.25, 1.1, uDrumPlace.w))+(noiseAt(P*.9)-.5)*.10*uDrumPlace.w;
      vec4 d = drumFace(q, uDrumMix.y);
      vec3 t = bronze(d, uDrumMix.y*1.3+uPointer.x)*1.08;
      float px = .004/uDrumPlace.z;
      vec3 f = mix(cave, t, 1.-smoothstep(.995, 1.004, r));
      f *= 1.-.55*(1.-smoothstep(.985, 1.05, abs(r-1.02)+.985))*step(1., r);
      float open = (1.-smoothstep(hole-px, hole+px, r))*step(.001, uDrumPlace.w);
      f += vec3(1., .74, .34)*exp(-abs(r-hole)*mix(26., 9., clamp(uDrumPlace.w, 0., 1.)))*step(.001, uDrumPlace.w)*.9;
      f = mix(f, through, open);
      col = mix(col, f, inCave*uDrumMix.x);
    }
    /* gờ đá quanh miệng hang, cùng màu với vách đảo */
    float lip = mouth*(1.13+(noiseAt(m*.55/max(uDrumMix.z, .1)+.3)-.5)*.30), g1 = noiseAt(m*.42+.6), g2 = noiseAt(m*1.6+.1);
    float slope = (g1-noiseAt(m*.42+.6-vec2(-.7, .7)*.016))*8.+(g2-noiseAt(m*1.6+.1-vec2(-.7, .7)*.022))*3.;
    vec3 rock = mix(mix(vec3(.23, .27, .28), vec3(.74, .75, .71), smoothstep(-.7, .5, slope)), mix(vec3(.050, .062, .055), vec3(.640, .450, .185), smoothstep(-.1, .9, slope)), uNight);
    rock *= mix(.55, 1., smoothstep(0., .035, (mr-mouth)/max(mouth, .02)));
    col = mix(col, rock, (1.-inCave)*(1.-smoothstep(lip-.008, lip+.008, mr))*uDrumMix.x);
  }
  /* thớ lụa rất mờ và bốn góc hơi sẫm */
  float weave = (sin(gl_FragCoord.x*2.1)*sin(gl_FragCoord.y*2.1))*.006;
  vec2 e = uv-.5;
  col *= 1.-dot(e, e)*mix(.12, .20, uNight);
  o = vec4(col+weave+(grain-.5)*.014, 1);
}
`;
  const QUAD_GLSL = `#version 300 es
in vec2 a;
out vec2 uv;
uniform vec4 uRect, uTileRect;
uniform vec2 uTurn;
uniform float uAspect;
void main() {
  vec2 k = a*.5+.5;
  uv = mix(uTileRect.xy, uTileRect.zw, k);
  vec2 c = (uRect.xy+uRect.zw)*.5, e = (mix(uRect.xy, uRect.zw, k)-c);
  e = vec2(e.x*uTurn.x-e.y*uTurn.y, e.x*uTurn.y+e.y*uTurn.x)+c;
  gl_Position = vec4(e.x/uAspect*2.-1., e.y*2.-1., 0, 1);
}
`;
  /* Vật nhỏ: thuyền, cò, cá, hoa đăng, sen, đom đóm */
  const PROP_GLSL = `#version 300 es
precision highp float;
in vec2 uv;
out vec4 o;
uniform sampler2D uTile, uNoise;
uniform vec4 uAmount;
uniform float uTime;
uniform vec2 uPointer;
${COLOR_GLSL}
void main() {
  vec2 k = uv;
  if(uAmount.w>0.) {
    float n = texture(uNoise, vec2(uv.x*3., uv.y*5.+uTime*.05)).r-.5;
    k.x += n*.012*uAmount.w;
  }
  vec4 c = texture(uTile, k);
  if(c.a<.004) discard;
  vec3 m = c.rgb/c.a;
  m.rg *= uAmount.y;
  /* ánh sáng cộng thêm vào nền: -1 đom đóm, -2 đèn đình */
  if(uAmount.y<0.) {
    float s = c.b*uAmount.x;
    o = vec4((uAmount.y>-1.5?vec3(.74, .90, .30):vec3(1., .60, .23))*s+vec3(.45, .35, .40)*s*s*s, 0.);
    return;
  }
  float glint = .55+.45*cos(6.283*(texture(uNoise, uv*2.).r*2.+uPointer.x*1.1));
  float q = c.a*uAmount.x;
  o = vec4(mix(inkDay(m, vec3(.90, .92, .86)), goldNight(m, glint), uAmount.z)*q, q*mix(1., 1.-.85*m.b*step(m.g+m.r, .02), uAmount.z));
}
`;
  /* vẽ phẳng rồi mới tới vật nhỏ: hoa văn trống, tấm vật và mặt trăng do landscape_props.js vẽ sẵn */
  const TILE_ASPECT = 1.5;
  /* chỗ đứng trước sau của các ngọn trong một hòn đảo, tính theo bề cao tấm núi */
  const peakDepth = z => .20 - .036 * Math.min(10, z);
  /* bờ trước của đảo, nơi có cây và đình */
  const SHORE_Z = -.215;
  /* ba lớp núi xa: [khoảng cách gần nhất, xa nhất, số ngọn, bề rộng một vòng lặp, cao thấp, cao nhất, sương, độ đậm sương thêm theo khoảng cách] */
  const FAR_LAYERS = [ [ 9.5, 14, 17, 34, 1.1, 3.3, .80 ], [ 4.6, 6.8, 12, 17, .42, 1.55, .64 ], [ 2.4, 3.4, 6, 10.5, .16, .66, .46 ] ];
  /* dải sương đứng giữa các lớp núi: [khoảng cách, bề ngang, bề cao, độ rõ, hạt giống] */
  const MIST_BANKS = [ [ 8.2, 46, 1.15, .80, .1 ], [ 3.9, 26, .52, .78, .45 ], [ 1.35, 14, .20, .66, .8 ], [ -.42, 6, .045, .42, .27 ] ];

  /* cảnh sống trong vịnh: [hình, chỗ đứng ngang, khoảng cách, bề cao, trôi, đèn lệch ngang, đèn cao] (đèn tính theo bề cao hình) */
  const LIFE_SPAN = 4.4;
  const BAY_LIFE = [
    [ "sail", .62, 1.5, .27, .0040, .33, .22 ], [ "sail", -1.30, 2.0, .24, -.0032, .33, .22 ], [ "sail", 1.86, 1.2, .20, .0050, .33, .22 ], [ "sail", -.38, 1.1, .19, .0036, .33, .22 ], [ "sail", 1.24, 2.4, .27, -.0030, .33, .22 ],
    [ "float_house", .98, .10, .090, 0, .54, .60 ], [ "float_house", 1.16, .26, .076, -.00001, .54, .60 ], [ "float_house", -.92, .34, .080, 0, .54, .60 ], [ "float_house", -1.10, .20, .066, -.00001, .54, .60 ],
    [ "raft", .30, -.72, .070, .0030, -.74, .44 ], [ "raft", -1.72, -.40, .066, -.0028, -.74, .44 ]
  ];

  function layoutFarRocks() {
    const r = seededRandom(29);
    const rocks = [];
    FAR_LAYERS.forEach(([near, far, count, span, low, tall, haze], layer) => {
      for (let i = 0; i < count; i++) {
        const c = r();
        const h = low + (tall - low) * c * c;
        rocks.push({
          x: (i + .15 + .7 * r()) / count * span, z: near + (far - near) * r(), span, haze: haze + .06 * r(), far: true,
          w: h * (.20 + .22 * r()) + .06 * near / 2, h, shape: Math.floor(r() * ROCK_SHAPES), turn: r() * 6.28, seed: r() * 40 + layer
        });
        if (r() < .6) {
          const q = rocks[rocks.length - 1];
          rocks.push({ ...q, x: q.x + q.w * (r() < .5 ? -1.5 : 1.5), z: q.z - .1, w: q.w * .8, h: q.h * (.35 + .3 * r()), shape: (q.shape + 3) % ROCK_SHAPES, turn: r() * 6.28 });
        }
      }
    });
    return rocks;
  }

  class LandscapePainter {
    constructor(canvas) {
      this.canvas = canvas;
      const gl = this.gl = canvas.getContext("webgl2", {
        alpha: false,
        antialias: false,
        powerPreference: "low-power"
      });
      if (!gl) {
        throw new Error("Trình duyệt này không có WebGL2.");
      }
      this._initGl();
      this.books = [];
      this.tiles = new Map;
      this.ripples = [];
      this.quality = 1;
      /* trạng thái camera và ánh sáng — giao diện đổi các số này, tranh chỉ vẽ theo
         lift: mắt cao hơn mặt nước bao nhiêu; depth: 0 là các cuốn đứng ngang hàng, 1 là cuốn không được chọn lùi xa vào sương */
      this.camera = { x: 0, zoom: 1, horizon: .385, anchorX: .5, mountainHeight: .42, gap: .7, lift: .055, depth: 0 };
      this.darkness = 0;
      this.axisAngle = 0;
      this.reveal = 1;
      this.mist = 1;
      this.pointer = [ .5, .5 ];
      /* mouth: miệng hang rộng tới đâu; exit: cửa ra bên kia; run: đã đi sâu bao nhiêu; lamp: đèn hắt trên vách hang */
      this.drum = { x: 0, y: 0, r: .1, hole: 0, alpha: 0, spin: 0, mouth: 0, exit: 0, run: 0, lamp: 1 };
      this.time = 20;
      this.bookAlpha = {};
      this.propsAlpha = 1;
      /* waterSpeed: nước chảy nhanh chậm khi tranh đang động; flow: tốc độ lúc này, do LandscapeView tăng giảm, 0 là lặng hẳn; coveredPart: phần dưới màn đã bị tờ giấy che, khỏi tô; storkHeight: cò bay cao thấp; clearLeft: bên trái chỗ này là chữ, cò không bay sang và mây tan bớt */
      this.lost = false;
      this.waterSpeed = 1;
      this.flow = 1;
      this.coveredPart = 0;
      this.storkHeight = .47;
      this.clearLeft = .10;
      /* activeBoat: thuyền đi theo việc {x, y, h, alpha, turn}, thay cho thuyền trôi tự do
         extraLanterns: hoa đăng đặt thêm {x, y, h, alpha}; hideBookLanterns: giấu hoa đăng của các cuốn
         inkRise: núi đang lên màu {i, u, oldTile: hòn núi cũ, strength}; gate: hai vách đá lướt qua hai bên khi vào vịnh, 0 đến 1 */
      /* corner: cảnh vật riêng của góc vịnh mà màn này đứng, đã tính sẵn chỗ trong vịnh (landscape_view.js) */
      this.corner = [];
      this.activeBoat = null;
      this.extraLanterns = [];
      this.hideBookLanterns = false;
      this.inkRise = null;
      this.gate = 0;
      /* discFront: vầng sáng đứng trước sương; halfShift: hai nửa trên và dưới lệch nhau (sai mật khẩu, hai ô chưa khớp) */
      this.discFront = 0;
      this.halfShift = 0;
      /* disc…: mặt trời và mặt trăng, cùng chỗ, cùng cỡ; farAlpha: núi xa rõ hay mờ; lotus: khóm sen ở góc; carp: có đàn cá hay không */
      this.discX = .8;
      this.discY = .2;
      this.discRadius = .064;
      this.discAlpha = 1;
      this.farAlpha = 1;
      this.lotus = 0;
      /* khóm sen đứng ở đâu theo bề ngang; null là góc trái */
      this.lotusX = null;
      /* máy quay đi hết quãng này là sang cuốn bên cạnh, có khóm sen mới ở góc; 0 là sen đứng yên */
      this.lotusStep = 0;
      this.carp = 1;
      this.farRocks = layoutFarRocks();
      this._buildShared();
      /* máy ngủ dậy hay card đồ họa bị giành mất: trong lúc chờ thì hiện tranh tĩnh, có lại thì dựng lại từ đầu */
      canvas.addEventListener("webglcontextlost", e => {
        e.preventDefault();
        this.lost = true;
        this.onLostChange?.(true);
      });
      canvas.addEventListener("webglcontextrestored", () => {
        try {
          this._initGl();
          this.sceneBuffer = this.reflectionBuffer = null;
          this.canvas.width = 1;
          this._buildShared();
        } catch (error) {
          this.onFailure?.(error);
          return;
        }
        this.lost = false;
        this.onLostChange?.(false);
      });
    }
    _initGl() {
      const gl = this.gl;
      this.programs = {};
      for (const [k, v, f] of [ [ "noise", VERTEX_GLSL, NOISE_TILE_GLSL ], [ "rock", ROCK_VERTEX, ROCK_FRAGMENT ], [ "card", CARD_VERTEX, CARD_FRAGMENT ], [ "compose", VERTEX_GLSL, COMPOSE_GLSL ], [ "prop", QUAD_GLSL, PROP_GLSL ] ]) {
        this.programs[k] = this._program(v, f);
      }
      /* biên dịch hỏng thì phải biết ngay lúc này, đừng đợi tới khung hình đầu tiên */
      for (const k in this.programs) {
        this._use(k);
      }
      this.quad = gl.createVertexArray();
      gl.bindVertexArray(this.quad);
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([ -1, -1, 1, -1, -1, 1, 1, 1 ]), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
      gl.disable(gl.DEPTH_TEST);
      gl.cullFace(gl.BACK);
    }
    _program(vs, fs) {
      const gl = this.gl;
      const p = gl.createProgram();
      for (const [t, s] of [ [ gl.VERTEX_SHADER, vs ], [ gl.FRAGMENT_SHADER, fs ] ]) {
        const h = gl.createShader(t);
        gl.shaderSource(h, s);
        gl.compileShader(h);
        gl.attachShader(p, h);
        p["_" + t] = h;
      }
      [ [ 0, "a" ], [ 0, "aPoint" ], [ 1, "aFace" ], [ 2, "aSkin" ] ].forEach(([i, name]) => vs.includes(` ${name};`) && gl.bindAttribLocation(p, i, name));
      gl.linkProgram(p);
      p.u = {};
      return p;
    }
    _use(k) {
      const gl = this.gl;
      const p = this.programs[k];
      if (!p.ok) {
        if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) {
          throw new Error(k + ": " + gl.getProgramInfoLog(p) + gl.getShaderInfoLog(p["_" + gl.FRAGMENT_SHADER]) + gl.getShaderInfoLog(p["_" + gl.VERTEX_SHADER]));
        }
        p.ok = true;
      }
      gl.useProgram(p);
      return n => p.u[n] ??= gl.getUniformLocation(p, n);
    }
    _texture(W, H, mipmap = false, repeat = false) {
      const gl = this.gl;
      const t = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texStorage2D(gl.TEXTURE_2D, mipmap ? Math.floor(Math.log2(Math.max(W, H))) + 1 : 1, gl.RGBA8, W, H);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mipmap ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      const w = repeat ? gl.REPEAT : gl.CLAMP_TO_EDGE;
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, w);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, w);
      const f = gl.createFramebuffer();
      gl.bindFramebuffer(gl.FRAMEBUFFER, f);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
      return { t, f, W, H };
    }
    /* khung vẽ có độ sâu để đá che nhau đúng; samples > 1 thì có thêm bản nhiều mẫu cho viền núi mịn */
    _depthTarget(W, H, samples) {
      const gl = this.gl;
      const k = this._texture(W, H);
      const count = Math.min(samples, gl.getParameter(gl.MAX_SAMPLES));
      const store = (format, attachment) => {
        const b = gl.createRenderbuffer();
        gl.bindRenderbuffer(gl.RENDERBUFFER, b);
        gl.renderbufferStorageMultisample(gl.RENDERBUFFER, count > 1 ? count : 0, format, W, H);
        gl.framebufferRenderbuffer(gl.FRAMEBUFFER, attachment, gl.RENDERBUFFER, b);
        return b;
      };
      k.stores = [];
      if (count > 1) {
        k.smooth = gl.createFramebuffer();
        gl.bindFramebuffer(gl.FRAMEBUFFER, k.smooth);
        k.stores.push(store(gl.RGBA8, gl.COLOR_ATTACHMENT0));
      }
      k.stores.push(store(gl.DEPTH_COMPONENT16, gl.DEPTH_ATTACHMENT));
      return k;
    }
    _drop(k) {
      const gl = this.gl;
      gl.deleteTexture(k.t);
      gl.deleteFramebuffer(k.f);
      k.stores?.forEach(b => gl.deleteRenderbuffer(b));
      if (k.smooth) {
        gl.deleteFramebuffer(k.smooth);
      }
    }
    _textureFromCanvas(c) {
      const gl = this.gl;
      const k = this._texture(c.width, c.height, true);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
      gl.bindTexture(gl.TEXTURE_2D, k.t);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, gl.RGBA, gl.UNSIGNED_BYTE, c);
      gl.generateMipmap(gl.TEXTURE_2D);
      return k;
    }
    _buildShared() {
      const gl = this.gl;
      this.noise = this._texture(512, 512, true, true);
      gl.viewport(0, 0, 512, 512);
      gl.disable(gl.BLEND);
      this._use("noise");
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      gl.bindTexture(gl.TEXTURE_2D, this.noise.t);
      gl.generateMipmap(gl.TEXTURE_2D);
      this.drumFace = this._textureFromCanvas(window.LandscapeProps.drawDrum(1024));
      this.propSheet = this._textureFromCanvas(window.LandscapeProps.drawPropSheet());
      this.moonDisc = this._textureFromCanvas(window.LandscapeProps.drawMoon(512));
      /* mỗi khối đá có ba bản: đủ mặt cho hòn đứng gần, thưa cho hòn vừa, rất thưa cho hòn nhỏ ở xa; cả ba dùng chung đỉnh */
      const shapes = LandscapePainter.shapes ??= Array.from({ length: ROCK_SHAPES }, (_, i) => buildRock(i));
      const parts = [ rockFaces(1), rockFaces(2), rockFaces(4) ];
      const faces = new Uint16Array(parts.reduce((n, q) => n + q.length, 0));
      let filled = 0;
      this.faces = parts.map(q => {
        faces.set(q, filled);
        filled += q.length;
        return [ q.length, (filled - q.length) * 2 ];
      });
      const faceBuffer = gl.createBuffer();
      this.rocks = shapes.map((data, i) => {
        const vao = gl.createVertexArray();
        gl.bindVertexArray(vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
        [ [ 3, 0 ], [ 3, 12 ], [ 2, 24 ] ].forEach(([size, offset], at) => {
          gl.enableVertexAttribArray(at);
          gl.vertexAttribPointer(at, size, gl.FLOAT, false, 32, offset);
        });
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, faceBuffer);
        if (!i) {
          gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, faces, gl.STATIC_DRAW);
        }
        return vao;
      });
      gl.bindVertexArray(this.quad);
    }

    /* ---------- đảo của một cuốn sách ---------- */

    /* mỗi ngọn là một khối đá; cây, đình, tháp mọc thêm khi sách dài ra. Đơn vị: bề cao tấm núi */
    _bookTile(b) {
      const { peaks, aspect } = layoutBookPeaks(b);
      const { highest, top, topX } = findSummit(peaks, b.chapterCount);
      const g = aspect / 2;
      const r = seededRandom(b.seed + 5);
      const rocks = peaks.map(p => ({
        peak: p, x: p.x - g, z: peakDepth(p.z), w: p.w * 1.12, h: p.y + p.h, sketch: p.sketch, haze: .22 * (1 - p.ink),
        shape: Math.floor(r() * 7), turn: r() * 6.28, seed: r() * 40
      }));
      const written = b.chapterCount > 0;
      if (written) {
        /* doi đất thấp ở bờ trước, chỗ dựng đình và trồng cây */
        rocks.push({ x: .19, z: SHORE_Z + .07, w: .155, d: .055, h: .040, sketch: 0, haze: 0, shape: 7, turn: 0, seed: 3 });
        rocks.push({ x: -.22, z: SHORE_Z + .06, w: .115, d: .05, h: .032, sketch: 0, haze: 0, shape: 7, turn: 0, seed: 8 });
      }
      rocks.sort((p, q) => q.z - p.z);
      const cards = [];
      const put = (name, x, h, y = .010, z = SHORE_Z, flip = false) => cards.push({ name, x, y, z, h, flip });
      if (b.chapterCount >= 100) {
        const p = peaks.filter(n => !n.sketch && n !== highest && n.z < 9).sort((a, c) => c.h - a.h)[1] || highest;
        put("tower", p.x - g + .012, .115, (p.y + p.h) * .955, peakDepth(p.z));
      }
      if (b.chapterCount >= 5) {
        put("banyan", .245, .155);
        put("hall", .125, .098, .008, SHORE_Z - .01);
      }
      if (written) {
        peaks.filter(n => !n.sketch && n.h > .22).slice(0, 4).forEach((n, i) => put("pine", n.x - g + (i % 2 ? -.30 : .30) * n.w, .098 + .02 * r(), (n.y + n.h) * (.46 + .16 * r()), peakDepth(n.z) - n.w * 1.02, i % 2 === 1));
        put("bamboo", -.255, .125);
        put("areca", -.185, .165);
      } else {
        put("bamboo", -.20, .095, 0);
      }
      if (b.chapterCount >= 60) {
        put("bamboo", .43, .13, 0, SHORE_Z, true);
        put("banyan", -.36, .125, 0, SHORE_Z, true);
        put("hall", -.44, .066, 0);
      }
      return { peaks, aspect, top, topX, rocks, cards, signature: bookSignature(b) };
    }
    setBooks(ds) {
      this.books = ds;
      const kept = new Set(ds.map(b => b.id));
      for (const id of [ ...this.tiles.keys() ]) {
        if (!kept.has(id)) {
          this.tiles.delete(id);
        }
      }
    }
    getTile(b) {
      const known = this.tiles.get(b.id);
      if (known?.signature === bookSignature(b)) {
        return known;
      }
      const tile = this._bookTile(b);
      this.tiles.set(b.id, tile);
      return tile;
    }
    /* dựng lại núi theo số liệu mới của sách, trả về hòn núi cũ (nếu có) để cảnh lên màu dùng */
    replaceTile(b) {
      const old = this.tiles.get(b.id) || null;
      this.tiles.set(b.id, this._bookTile(b));
      return old;
    }
    deleteTile() {}

    /* chân dung một ngọn núi (một hồi) thành ảnh nhỏ đặt trên giấy: vẽ lại đúng ngọn ấy, bỏ các ngọn khác */
    drawActPortrait(b, act, night) {
      if (this.lost) {
        return null;
      }
      const book = this.books.find(q => q.id === b.id);
      const k = book && this.getTile(book);
      const main = k && (k.rocks.find(q => q.peak?.act === act) || k.rocks.find(q => q.sketch));
      if (!main) {
        return null;
      }
      const gl = this.gl;
      const kept = k.rocks.filter(q => q === main || main.peak.act && q.peak?.sideOf === main.peak.act);
      const halfWidth = Math.min(.34, Math.max(...kept.map(q => Math.abs(q.x - main.x) + q.w * 1.6)));
      const height = main.h * 1.10;
      const H = Math.round(300 * Math.min(1, height));
      const W = Math.max(8, Math.round(halfWidth * 2 / height * H));
      const target = this._depthTarget(W, H, 4);
      gl.bindFramebuffer(gl.FRAMEBUFFER, target.smooth || target.f);
      gl.viewport(0, 0, W, H);
      gl.clearColor(0, 0, 0, 0);
      gl.disable(gl.SCISSOR_TEST);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      const u = this._beginRocks({ eye: [ main.x, 0, 3, 3 / height ], frame: [ W / H, .5, .03 ], flip: 1, night: night ? 1 : 0, size: [ W, H ], disc: [ -.3, .9, .01, 0 ] });
      gl.uniform1f(u("uFoot"), 1);
      kept.forEach(q => this._drawRock(u, { ...q, haze: 0, alpha: 1 }, true));
      gl.uniform1f(u("uFoot"), 0);
      this._resolve(target);
      const d = new Uint8Array(W * H * 4);
      gl.bindFramebuffer(gl.FRAMEBUFFER, target.f);
      gl.readPixels(0, 0, W, H, gl.RGBA, gl.UNSIGNED_BYTE, d);
      this._drop(target);
      this._endRocks();
      const c = document.createElement("canvas");
      c.width = W;
      c.height = H;
      const g = c.getContext("2d");
      const image = g.createImageData(W, H);
      for (let i = 0; i < d.length; i += 4) {
        const j = (H - 1 - Math.floor(i / 4 / W)) * W * 4 + i % (W * 4);
        const a = d[i + 3];
        for (let n = 0; n < 3 && a; n++) {
          image.data[j + n] = Math.min(255, d[i + n] * 255 / a);
        }
        image.data[j + 3] = a;
      }
      g.putImageData(image, 0, 0);
      return c.toDataURL();
    }

    /* luôn đo thẳng từ trang, vì màn có thể đặt tranh trước khung hình đầu tiên */
    get aspect() {
      const r = this.canvas.getBoundingClientRect();
      return r.width / Math.max(1, r.height);
    }
    _resize() {
      const r = this.canvas.getBoundingClientRect();
      const d = Math.min(devicePixelRatio || 1, 1.5);
      let w = r.width * d;
      let h = r.height * d;
      const pixelLimit = 1.25e6 * this.quality;
      const k = Math.min(1, Math.sqrt(pixelLimit / (w * h)));
      w = Math.max(2, Math.round(w * k));
      h = Math.max(2, Math.round(h * k));
      if (this.canvas.width !== w || this.canvas.height !== h || !this.sceneBuffer) {
        this.canvas.width = w;
        this.canvas.height = h;
        for (const q of [ "sceneBuffer", "reflectionBuffer" ]) {
          if (this[q]) {
            this._drop(this[q]);
          }
        }
        this.sceneBuffer = this._depthTarget(Math.round(w * SCENE_SCALE), Math.round(h * SCENE_SCALE), 4);
        this.reflectionBuffer = this._depthTarget(Math.ceil(w * .5), Math.ceil(h * .5), 1);
      }
    }

    /* ---------- đặt sách trong vịnh ---------- */

    _eye(zoom = this.camera.zoom) {
      const c = this.camera;
      return [ c.x, c.lift ?? .055, EYE_DISTANCE / zoom, EYE_DISTANCE ];
    }
    /* cuốn cách cuốn đang xem d chỗ thì đứng ở đâu trong vịnh */
    _bookSpot(slot, spread = 1) {
      const c = this.camera;
      const d = slot - c.x / c.gap;
      const k = c.depth || 0;
      const m = Math.abs(d);
      return { x: c.x + c.gap * (d * (1 - k) + k * Math.sign(d) * 1.36 * spread * Math.pow(m, 1.28)), z: k * .95 * m, away: k * m };
    }
    toScreenX(wx) {
      const c = this.camera;
      return this.aspect * c.anchorX + (wx - c.x) * c.zoom;
    }
    placeBook(i) {
      const c = this.camera;
      const b = this.books[i];
      const tile = b && this.getTile(b);
      const spot = this._bookSpot(b?.slot ?? i, b?.spread);
      const eye = this._eye();
      const z = eye[3] / (eye[2] + spot.z);
      const base = c.horizon - eye[1] * z;
      const summit = b ? summitOf(b, tile) : .6;
      return {
        x: this.aspect * c.anchorX + (spot.x - c.x) * z,
        base,
        height: c.mountainHeight * z,
        top: base + c.mountainHeight * z * summit,
        summit,
        tile,
        scale: z,
        away: spot.away
      };
    }

    /* ---------- vẽ đá ---------- */

    _beginRocks({ eye, frame, flip, night, size, disc, turn = null }) {
      const gl = this.gl;
      const u = this._use("rock");
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, this.noise.t);
      gl.uniform1i(u("uNoise"), 0);
      gl.uniform4fv(u("uEye"), eye);
      gl.uniform3fv(u("uFrame"), frame);
      gl.uniform1f(u("uFlip"), flip);
      this._setNight(u, night, turn);
      gl.uniform1f(u("uTime"), this.time);
      gl.uniform2f(u("uPointer"), this.pointer[0], this.pointer[1]);
      gl.uniform2f(u("uScreen"), size[0], size[1]);
      gl.uniform4fv(u("uDisc"), disc);
      gl.enable(gl.DEPTH_TEST);
      gl.depthMask(true);
      gl.depthFunc(gl.LEQUAL);
      gl.enable(gl.CULL_FACE);
      gl.frontFace(flip > 0 ? gl.CW : gl.CCW);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      this.rockView = { eye, frame, flip, disc, pixels: size[1] };
      return u;
    }
    _endRocks() {
      const gl = this.gl;
      gl.bindVertexArray(this.quad);
      gl.disable(gl.DEPTH_TEST);
      gl.disable(gl.CULL_FACE);
      gl.colorMask(true, true, true, true);
    }
    _drawRock(u, q, fine) {
      const gl = this.gl;
      const { eye, frame, disc } = this.rockView;
      const scale = eye[3] / (eye[2] + q.z);
      if (eye[2] + q.z < .06 || q.alpha <= .01) {
        return;
      }
      const x = frame[0] * frame[1] + (q.x - eye[0]) * scale;
      const reach = q.w * 2.2 * scale;
      if (x + reach < 0 || x - reach > frame[0]) {
        return;
      }
      gl.uniform3f(u("uPlace"), q.x, 0, q.z);
      gl.uniform3f(u("uSize"), q.w, q.h, q.d ?? q.w * .92);
      gl.uniform2f(u("uTurn"), Math.cos(q.turn), Math.sin(q.turn));
      gl.uniform3f(u("uLook"), q.seed, q.alpha, q.sketch || 0);
      gl.uniform1f(u("uHaze"), q.haze);
      gl.uniform1f(u("uRise"), q.rise || 0);
      gl.uniform1f(u("uDetail"), Math.min(1, 1.25 - q.haze));
      gl.uniform1f(u("uMelt"), q.far ? disc[3] : 0);
      const l = [ .75 * Math.max(-1, Math.min(1, (disc[0] - x) * 3)), .50, -.52 ];
      const n = Math.hypot(...l);
      gl.uniform3f(u("uLight"), l[0] / n, l[1] / n, l[2] / n);
      gl.bindVertexArray(this.rocks[q.shape]);
      /* cao bao nhiêu điểm ảnh thì dùng chừng ấy mặt đá */
      const [count, from] = this.faces[fine ? 0 : q.h * scale * this.rockView.pixels > 170 ? 1 : 2];
      /* đá trong mờ: ghi độ sâu trước, để không thấy mặt sau xuyên qua */
      if (q.alpha < .99 || q.sketch) {
        gl.colorMask(false, false, false, false);
        gl.drawElements(gl.TRIANGLES, count, gl.UNSIGNED_SHORT, from);
        gl.colorMask(true, true, true, true);
      }
      gl.drawElements(gl.TRIANGLES, count, gl.UNSIGNED_SHORT, from);
    }
    _resolve(target) {
      if (!target.smooth) {
        return;
      }
      const gl = this.gl;
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER, target.smooth);
      gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, target.f);
      gl.disable(gl.SCISSOR_TEST);
      gl.blitFramebuffer(0, 0, target.W, target.H, 0, 0, target.W, target.H, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    }

    /* mọi thứ đứng trong vịnh, xếp từ xa tới gần */
    _listScene() {
      const c = this.camera;
      const list = [];
      const farZoom = 1 + (c.zoom - 1) * FAR_DOLLY;
      const farEye = this._eye(farZoom);
      const clear = 1 - this.farAlpha;
      for (const q of this.farRocks) {
        const x = ((q.x - c.x * .82) % q.span + q.span * 1.5) % q.span - q.span / 2 + c.x;
        /* gần hết vòng lặp thì mờ đi, để núi không bật ra ở rìa màn */
        const edge = Math.min(1, (q.span / 2 - Math.abs(x - c.x)) / (q.span * .06));
        list.push({ ...q, x, eye: farEye, haze: q.haze + (1 - q.haze) * clear * .62, alpha: edge * (1 - clear * .35), order: 100 + q.z });
      }
      for (const [z, w, h, alpha, seed] of MIST_BANKS) {
        list.push({ mist: true, x: c.x, z, w, h, alpha: Math.min(1, alpha * (.45 + .55 * this.mist) * (.5 + .5 * this.farAlpha)), seed, eye: z > 1.8 ? farEye : null, order: z > 1.8 ? 100 + z : z });
      }
      this.halls = [];
      const size = c.mountainHeight;
      this.books.forEach((b, i) => {
        const m = this.bookAlpha[i] ?? 1;
        const at = this.placeBook(i);
        if (m <= .01 || at.x < -1.2 || at.x > this.aspect + 1.2) {
          return;
        }
        const spot = this._bookSpot(b.slot ?? i, b.spread);
        const haze = Math.min(.74, 1 - Math.exp(-spot.away * .42)) + (1 - m) * .25;
        const M = this.inkRise && this.inkRise.i === i ? this.inkRise : null;
        const u = M && M.u < 1 ? Math.max(.001, M.u) : 0;
        const put = (tile, rise) => {
          for (const q of tile.rocks) {
            const z = spot.z + q.z * size;
            list.push({ ...q, x: spot.x + q.x * size, z, w: q.w * size, h: q.h * size, d: q.d && q.d * size, haze: Math.min(.85, haze + q.haze), alpha: m, rise, near: spot.away < .6, order: z });
          }
          for (const q of tile.cards) {
            const z = spot.z + q.z * size;
            const card = { card: q.name, flip: q.flip, x: spot.x + q.x * size, y: q.y * size, z, h: q.h * size, alpha: rise ? m * Math.max(0, rise > 0 ? rise * 3 - 2 : 1 + rise * 3) : m, haze, order: z - .001 };
            list.push(card);
            if (q.name === "hall") {
              this.halls.push(card);
            }
          }
        };
        if (u && M.oldTile) {
          put(M.oldTile, -u);
        }
        put(at.tile, u);
      });
      /* làng chài và thuyền bè trong vịnh; chỗ có chữ thì chừa ra */
      this.lamps = [];
      for (const [ name, x0, z, h, drift, lampX, lampY ] of BAY_LIFE) {
        const x = ((x0 + drift * this.time - c.x) % LIFE_SPAN + LIFE_SPAN * 1.5) % LIFE_SPAN - LIFE_SPAN / 2 + c.x;
        const near = c.lift ?? .055;
        const far = EYE_DISTANCE / c.zoom + z;
        const k = EYE_DISTANCE / Math.max(.05, far);
        const at = this.aspect * c.anchorX + (x - c.x) * k;
        const edge = Math.min(1, (LIFE_SPAN / 2 - Math.abs(x - c.x)) * 4, Math.max(0, far - .25) * 3);
        const alpha = edge * Math.max(0, Math.min(1, (at - this.clearLeft - h) * 7)) * (this.lifeAlpha ?? 1);
        if (alpha > .02) {
          const q = { card: name, flip: drift < 0, x, y: -.004 + .0015 * Math.sin(this.time * .8 + x0 * 9), z, h, alpha, haze: Math.max(0, Math.min(.6, (z + .4) * .22)), order: z };
          list.push(q);
          this.lamps.push({ x: at + (drift < 0 ? -1 : 1) * lampX * h * k, y: c.horizon + (h * lampY - near) * k, h: h * k, alpha: alpha * (1 - q.haze), seed: x0 });
        }
      }
      this.cornerLanterns = [];
      for (const q of this.corner) {
        const bob = q.up ? .004 * Math.sin(this.time * .4 + q.x * 5) : .0015 * Math.sin(this.time * .8 + q.x * 9);
        const order = q.z;
        if (q.land) {
          list.push({ x: q.x, z: q.z, w: q.land, d: q.land * .34, h: q.h, sketch: 0, haze: q.haze, shape: 7, turn: 0, seed: 3, alpha: q.alpha, near: true, order: order + .001 });
          continue;
        }
        let alpha = q.alpha;
        if (q.up) {
          /* trên trời: ban ngày là cò, là diều; ban đêm chỗ ấy là đèn trời */
          const k = EYE_DISTANCE / (EYE_DISTANCE / c.zoom + q.z);
          const x = this.aspect * c.anchorX + (q.x - c.x) * k;
          const y = c.horizon + (q.y + bob - (c.lift ?? .055)) * k;
          const night = this.nightAt(x, y);
          alpha *= 1 - night;
          if (night && !(q.flap % 2)) {
            this.cornerLanterns.push([ x, y + (q.flap % 4 ? .022 : 0), .030 + .010 * Math.sin(q.x * 11), q.alpha * night * .9 ]);
          }
        }
        const card = { card: q.flap === undefined ? q.name : "stork" + Math.floor((this.time * 7 + q.flap * 2.3) % 8), flip: q.flip, x: q.x, y: q.y + (q.still ? 0 : bob), z: q.z, h: q.h, alpha, haze: q.haze, order };
        list.push(card);
        if (q.name === "hall") {
          this.halls.push(card);
        }
        const life = BAY_LIFE.find(b => b[0] === q.name);
        if (life) {
          const k = EYE_DISTANCE / (EYE_DISTANCE / c.zoom + q.z);
          this.lamps.push({ x: this.aspect * c.anchorX + (q.x - c.x) * k + (q.flip ? -1 : 1) * life[5] * q.h * k, y: c.horizon + (q.h * life[6] - (c.lift ?? .055)) * k, h: q.h * k, alpha: q.alpha * (1 - q.haze), seed: q.x });
        }
      }
      /* hai vách đá đứng ở cửa vịnh, máy quay lướt qua giữa khi mở sách */
      if (this.gate > 0) {
        const s = Math.max(.7, this.aspect / 2);
        [ [ -.50, -.34, .13, .62, 2, 1 ], [ .46, -.46, .12, .54, 4, 2.6 ], [ -.33, -.78, .085, .40, 5, .4 ], [ .30, -.92, .07, .46, 3, 5 ], [ .62, .12, .16, .80, 1, 4 ] ].forEach(([x, z, w, h, shape, turn], j) =>
          list.push({ x: c.x + x * s * (1.6 - .6 * this.gate), z, w, h, shape, turn, seed: j * 7 + 2, sketch: 0, haze: .05 + (1 - this.gate) * .5, alpha: this.gate, near: true, order: z }));
      }
      return list.sort((a, b) => b.order - a.order);
    }
    _drawScene(list, target, flip) {
      const gl = this.gl;
      const c = this.camera;
      const eye = this._eye();
      const frame = [ this.aspect, c.anchorX, c.horizon ];
      const d = flip > 0 ? this.upperDisc : this.lowerDisc;
      const view = { eye, frame, flip, night: this.night, turn: this.turn, size: [ target.W, target.H ], disc: [ d.x, d.y, d.r, this.discAlpha ] };
      gl.bindFramebuffer(gl.FRAMEBUFFER, target.smooth || target.f);
      gl.viewport(0, 0, target.W, target.H);
      gl.depthMask(true);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      if (this.coveredPart > 0) {
        gl.enable(gl.SCISSOR_TEST);
        const y = Math.floor(this.coveredPart * target.H);
        gl.scissor(0, y, target.W, target.H - y);
      }
      let kind = "";
      let u = null;
      let eyeNow = null;
      for (const q of list) {
        if (q.alpha <= .01) {
          continue;
        }
        const e = q.eye || eye;
        const next = q.mist || q.card ? "card" : "rock";
        if (next !== kind || eyeNow !== e) {
          kind = next;
          eyeNow = e;
          u = kind === "rock" ? this._beginRocks({ ...view, eye: e }) : this._beginCards({ ...view, eye: e });
        }
        if (kind === "rock") {
          this._drawRock(u, q, flip > 0 && q.near);
        } else {
          this._drawCard(u, q, e);
        }
      }
      this._endRocks();
      this._resolve(target);
      gl.disable(gl.SCISSOR_TEST);
    }
    _beginCards({ eye, frame, flip, night, size, turn }) {
      const gl = this.gl;
      const u = this._use("card");
      gl.bindVertexArray(this.quad);
      gl.disable(gl.CULL_FACE);
      gl.enable(gl.DEPTH_TEST);
      gl.depthMask(false);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      [ [ this.propSheet, "uTile" ], [ this.noise, "uNoise" ] ].forEach(([k, n], i) => {
        gl.activeTexture(gl.TEXTURE0 + i);
        gl.bindTexture(gl.TEXTURE_2D, k.t);
        gl.uniform1i(u(n), i);
      });
      gl.uniform4fv(u("uEye"), eye);
      gl.uniform3fv(u("uFrame"), frame);
      gl.uniform1f(u("uFlip"), flip);
      gl.uniform2f(u("uCell"), frame[0] / size[0], 1 / size[1]);
      this._setNight(u, night, turn);
      gl.uniform1f(u("uTime"), this.time);
      return u;
    }
    _drawCard(u, q, eye) {
      const gl = this.gl;
      if (eye[2] + q.z < .08) {
        return;
      }
      gl.uniform3f(u("uPlace"), q.x, q.y || 0, q.z);
      if (q.mist) {
        gl.uniform2f(u("uSize"), q.w, q.h);
        gl.uniform4f(u("uTileRect"), 0, 0, 1, 1);
        gl.uniform4f(u("uAmount"), q.alpha, 0, 1, q.seed);
      } else {
        const v = window.LandscapeProps.PROPS[q.card];
        gl.uniform2f(u("uSize"), q.h * v.ratio, q.h);
        gl.uniform4f(u("uTileRect"), q.flip ? v.u1 : v.u0, 1 - v.v1, q.flip ? v.u0 : v.u1, 1 - v.v0);
        gl.uniform4f(u("uAmount"), q.alpha, q.haze, 0, 0);
      }
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      if (!q.mist) {
        gl.uniform4f(u("uTileRect"), 0, 0, 1, 1);
      }
    }

    draw(dt) {
      if (this.lost) {
        return;
      }
      const gl = this.gl;
      const c = this.camera;
      this.time += dt * this.flow;
      this._resize();
      this.hasPendingTiles = false;
      const A = this.aspect;
      /* đổi nền: thế giới bên kia loang ra từ vật sáng dưới nước cho đầy nửa dưới, cả hai nửa quay nửa vòng, rồi nửa cũ khép về vật sáng của nó */
      const part = this.axisAngle - Math.floor(this.axisAngle);
      const isTurning = part > .0005 && part < .9995;
      this.night = (isTurning ? Math.floor(this.axisAngle) : Math.round(this.axisAngle)) % 2;
      this.turn = null;
      if (isTurning) {
        const step = (a, b) => {
          const v = Math.max(0, Math.min(1, (part - a) / (b - a)));
          return v * v * (3 - 2 * v);
        };
        const angle = Math.PI * step(.10, .90);
        const core = this.discRadius * 1.2;
        this.turn = {
          x: A * this.discX, y: c.horizon, reach: this.discY, nx: Math.sin(angle), ny: Math.cos(angle),
          open: core + 3 * Math.pow(step(0, .36), 1.5), close: core + 3 * Math.pow(1 - step(.64, 1), 1.5), glow: .5 + .5 * Math.sin(Math.PI * part)
        };
      }
      /* vật sáng trên trời và bóng của nó dưới nước: thẳng hàng, cùng cỡ, cách mép nước bằng nhau */
      const cx = this.axisX = A * this.discX;
      const shift = this.halfShift || 0;
      this.upperDisc = { x: cx - shift, y: c.horizon + this.discY, r: this.discRadius };
      this.lowerDisc = { x: cx + shift, y: c.horizon - this.discY, r: this.discRadius };
      const D = this.drum;
      const covered = D.alpha > .99 && D.mouth > 2.4 && D.hole < .01;
      if (!covered) {
        const list = this._listScene();
        this._drawScene(list, this.reflectionBuffer, -1);
        this._drawScene(list, this.sceneBuffer, 1);
      }
      /* ghép */
      const u = this._use("compose");
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.viewport(0, 0, this.canvas.width, this.canvas.height);
      gl.disable(gl.BLEND);
      if (this.coveredPart > 0) {
        gl.enable(gl.SCISSOR_TEST);
        const y = Math.floor(this.coveredPart * this.canvas.height);
        gl.scissor(0, y, this.canvas.width, this.canvas.height - y);
      }
      [ [ this.sceneBuffer, "uScene" ], [ this.reflectionBuffer, "uReflection" ], [ this.noise, "uNoise" ], [ this.drumFace, "uDrum" ], [ this.moonDisc, "uMoonDisc" ] ].forEach(([k, n], i) => {
        gl.activeTexture(gl.TEXTURE0 + i);
        gl.bindTexture(gl.TEXTURE_2D, k.t);
        gl.uniform1i(u(n), i);
      });
      gl.uniform1f(u("uAspect"), A);
      gl.uniform1f(u("uHorizon"), c.horizon);
      gl.uniform1f(u("uTime"), this.time);
      this._setNight(u, this.night, this.turn);
      gl.uniform1f(u("uReveal"), this.reveal);
      gl.uniform1f(u("uMist"), this.mist);
      gl.uniform1f(u("uDiscFront"), this.discFront);
      gl.uniform1f(u("uTravel"), 1.6 - 1.6 / Math.max(.2, c.zoom));
      gl.uniform2f(u("uPointer"), this.pointer[0] * A, this.pointer[1]);
      gl.uniform2f(u("uWind"), c.x * .30, 0);
      gl.uniform1f(u("uCalm"), this.clearLeft);
      gl.uniform4f(u("uUpperBase"), this.upperDisc.x, this.upperDisc.y, this.discRadius, this.discAlpha);
      gl.uniform4f(u("uLowerBase"), this.lowerDisc.x, this.lowerDisc.y, this.discRadius, this.discAlpha);
      this.ripples = this.ripples.filter(s => this.time - s.t0 < (s.k < 0 ? 4 : 2.6));
      const rippleData = new Float32Array(16);
      this.ripples.slice(-4).forEach((s, i) => rippleData.set([ s.x, s.y, this.time - s.t0, s.k ], i * 4));
      gl.uniform4fv(u("uRipple"), rippleData);
      gl.uniform4f(u("uDrumPlace"), D.x, D.y, D.r, D.hole);
      gl.uniform3f(u("uDrumMix"), D.alpha, D.spin, D.mouth);
      gl.uniform4f(u("uCave"), D.exit, D.run, D.lamp, 0);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      if (this.propsAlpha > .01 && !covered) {
        this._drawProps();
      }
      gl.disable(gl.SCISSOR_TEST);
    }
    /* cá ở rải trong vịnh, mỗi con quẩn quanh chỗ của mình; máy quay đi ngang thì chúng trôi qua cùng nhịp với thuyền */
    listFish(t) {
      const c = this.camera;
      const span = this.aspect + 1;
      const from = Math.max(.82, this.clearLeft);
      return Array.from({ length: 15 }, (_, i) => {
        const depth = i * .47 % 1;
        const a = t * (.085 + .03 * (i * .618 % 1)) + i * 2.4;
        const wide = .055 + .05 * (i * .382 % 1);
        const home = ((i + .5 * (i * .725 % 1)) / 15 * span - c.x * (1.2 - .15 * depth)) % span;
        const x = (home + span) % span - .5 + wide * Math.sin(a);
        const show = Math.max(0, Math.min(1, (x - from) * 6)) * Math.min(1, Math.abs(Math.cos(a)) * 2.6);
        return { x, y: c.horizon * (.42 + .40 * depth) + .020 * Math.sin(a * 1.6 + i * 1.3), h: .068 - .003 * (i % 5), i, show, toRight: Math.cos(a) > 0, tilt: .28 * Math.cos(a * 1.6 + i * 1.3) };
      });
    }
    /* chỗ đứng của khóm sen gần người xem: lướt sang cuốn khác thì khóm cũ trôi đi, khóm mới tới */
    lotusSpots() {
      if (this.lotusX === null) {
        return [ { x: .17, show: 1 } ];
      }
      const step = this.lotusStep ? this.camera.x / this.lotusStep : 0;
      const part = step - Math.floor(step + .001);
      return [ -part, 1 - part ].map(k => ({ x: this.lotusX + k * .95, show: Math.max(0, Math.min(1, (k * .95 + .75) * 2)) })).filter(q => q.show > .01 && q.x < this.aspect + .5);
    }
    /* bờ gần bên khóm sen: lau sậy, con cò đứng, thỉnh thoảng một con quẫy khỏi mặt nước */
    _drawNearShore(t) {
      const c = this.camera;
      const side = this.lotusX !== null ? -1 : 1;
      const drop = -(c.zoom - 1) * .5 - (1 - this.lotus) * .3;
      for (const q of this.lotusSpots()) {
        const night = this.nightAt(q.x + side * .30, .08);
        const alpha = this.lotus * q.show;
        this._drawProp("reeds", q.x + side * .27, -.050 + drop, .235 * c.zoom, { night, alpha, flip: side > 0, turn: .018 * Math.sin(t * .6 + 1) + .008 * Math.sin(t * 1.7) });
        this._drawProp("egret", q.x + side * .355, .030 + drop, .100 * c.zoom, { night, alpha, flip: side < 0 });
      }
      const base = this.lotusX ?? .17;
      const night = this.nightAt(base + side * .30, .08);
      const round = Math.floor(t / 13);
      const u = (t / 13 - round) * 13 / 1.15;
      if (this._leapRound !== round) {
        this._leapRound = round;
        this._leapFrom = c.x;
      }
      const x0 = base + side * (.52 + .30 * (round * .618 % 1)) - (c.x - this._leapFrom) * 1.1;
      if (u < 1 && this.lotus > .9 && x0 > this.clearLeft + .3) {
        const x = x0 + side * .13 * u;
        const y0 = c.horizon * .46;
        this._drawProp("carp" + Math.floor(u * 7), x, y0 + .115 * 4 * u * (1 - u) - .02, .062, { flip: side > 0, night, alpha: Math.min(1, u * 9, (1 - u) * 9), turn: side * (.95 - 1.9 * u) });
        if (this._leap !== round) {
          this._leap = round;
          this.addRipple(x0, y0);
        }
      } else if (u >= 1 && u < 1.2 && this._leap === round) {
        this._leap = -1;
        this.addRipple(x0 + side * .13, c.horizon * .46);
      }
    }
    addRipple(x, y, k = -1) {
      if (k <= -1) {
        this.startle = { x, y, t0: this.time };
      }
      this.ripples.push({ x, y, t0: this.time, k });
      if (this.ripples.length > 4) {
        this.ripples.shift();
      }
    }
    /* cả vịnh cùng là ngày hoặc cùng là đêm */
    _setNight(u, night, turn) {
      const gl = this.gl;
      gl.uniform1f(u("uBaseNight"), night);
      gl.uniform4f(u("uTurnLine"), turn ? turn.nx : 0, turn ? turn.ny : 1, turn ? turn.open : 0, turn ? turn.close : 9);
      gl.uniform4f(u("uTurnPlace"), turn ? turn.x : 0, turn ? turn.y : 0, turn ? turn.reach : 0, turn ? turn.glow : 0);
    }
    /* chỗ (x, y) đang là ngày hay đêm; cùng cách tính với setNight trong GLSL */
    nightAt(x, y) {
      const q = this.turn;
      if (!q) {
        return Math.round(this.axisAngle) % 2;
      }
      const dx = x - q.x;
      const dy = y - q.y;
      const opened = Math.max(dx * q.nx + dy * q.ny, Math.hypot(dx + q.nx * q.reach, dy + q.ny * q.reach) - q.open);
      const isOther = Math.min(opened, q.close - Math.hypot(dx - q.nx * q.reach, dy - q.ny * q.reach)) < 0;
      return isOther ? 1 - this.night : this.night;
    }
    themeAt(x, y) {
      return this.nightAt(x, y) ? "dark" : "light";
    }
    /* màn đăng nhập: đốm sáng không được nổi lên trước vầng sáng có ô nhập */
    isBehindDoor(x, y) {
      return this.discFront > .5 && Math.hypot(x - this.aspect * this.discX, y - this.camera.horizon) < this.discRadius * 1.04;
    }
    _drawProp(name, x, y, h, {flip = 0, night = 0, alpha = 1, reflection = 0, turn = 0, inked = 1, shimmer = 0} = {}) {
      const gl = this.gl;
      const u = this._propUniform;
      const v = window.LandscapeProps.PROPS[name];
      const w = h * v.ratio;
      if (x + w < 0 || x - w > this.aspect || inked < 0 && this.isBehindDoor(x, y + h / 2)) {
        return;
      }
      const q = (y0, y1, upright, a, shimmer) => {
        gl.uniform4f(u("uRect"), x - w / 2, y0, x + w / 2, y1);
        gl.uniform4f(u("uTileRect"), flip ? v.u1 : v.u0, upright ? 1 - v.v1 : 1 - v.v0, flip ? v.u0 : v.u1, upright ? 1 - v.v0 : 1 - v.v1);
        gl.uniform4f(u("uAmount"), a * this.propsAlpha, inked, night, shimmer);
        gl.uniform2f(u("uTurn"), Math.cos(turn), Math.sin(turn));
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      };
      if (reflection) {
        q(y - h * .74 - reflection, y - reflection + h * .26, false, alpha * .30, 1);
      }
      q(y, y + h, true, alpha, shimmer);
    }
    _drawProps() {
      const gl = this.gl;
      const u = this._propUniform = this._use("prop");
      const c = this.camera;
      const t = this.time;
      const A = this.aspect;
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, this.propSheet.t);
      gl.uniform1i(u("uTile"), 0);
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, this.noise.t);
      gl.uniform1i(u("uNoise"), 1);
      gl.uniform1f(u("uAspect"), A);
      gl.uniform1f(u("uTime"), t);
      gl.uniform2f(u("uPointer"), this.pointer[0], this.pointer[1]);
      /* đèn trong đình: ban đêm sáng hẳn, ban ngày không thắp; bóng đèn run theo mặt nước */
      const eye = this._eye();
      for (const q of this.halls || []) {
        const k = eye[3] / (eye[2] + q.z);
        const x = A * c.anchorX + (q.x - eye[0]) * k;
        const alpha = q.alpha * this.nightAt(x, c.horizon + .02) * (1 - q.haze) * (.94 + .06 * Math.sin(t * 2.3 + q.x * 9));
        if (alpha > .02) {
          this._drawProp("hall_light", x, c.horizon + (q.y - eye[1]) * k, q.h * k, { alpha, inked: -2 });
          this._drawProp("hall_light", x, c.horizon - (q.y + q.h + eye[1]) * k, q.h * k, { alpha: alpha * .8, inked: -2, turn: Math.PI, shimmer: 1 });
        }
      }
      /* bên ngày: đàn cò trên trời, đàn cá chép dưới nước. Bên đêm: đom đóm (vẽ sau cùng) */
      const L = A + 1.6;
      const cx = (t * .016 + .50 * L) % L - .8;
      const flockX = A - cx - c.x * .22 * c.zoom;
      /* cò bay ngang sau tên sách thì mờ vào sương, để tên luôn dễ đọc */
      const k1 = v => Math.max(0, Math.min(1, v));
      const names = this.lotus > .5 && !this.discFront ? this.books.map((b, i) => this.placeBook(i)).filter(v => v.tile && v.x > -.3 && v.x < A + .3) : [];
      /* cuốn đang chọn có tên dưới nước nên trời trên đảo ấy không phải chừa */
      const hiddenByName = (x, y) => names.reduce((a, v) => Math.max(a, k1(v.away * 2 - .4) * k1((.27 - Math.abs(x - v.x)) * 14) * k1((y - v.top + .05) * 25) * k1((v.top + .15 - y) * 25)), 0);
      /* mây cuộn và diều sáo ở phía sau đàn cò; tên sách nằm đâu thì mây ở đó tan bớt */
      if (this.storkHeight < 1) {
        for (const [ name, x, y, h, alpha, turn ] of window.LandscapeProps.listSkyLife(this, t)) {
          const half = h * window.LandscapeProps.PROPS[name].ratio * .4;
          const hidden = Math.max(...[ -half * .6, 0, half * .6 ].map(dx => hiddenByName(x + dx, y + h * .4)));
          this._drawProp(name, x, y, h, { alpha: alpha * (1 - .85 * hidden), night: this.nightAt(x, y), turn });
        }
      }
      for (let i = 0; i < 7; i++) {
        const j = i - 3;
        const m = Math.abs(j);
        const x = flockX + m * .040 + i % 2 * .010;
        const y = c.horizon + this.storkHeight + j * .019 + .012 * Math.sin(t * .31 + i) - m * .004;
        const f = Math.floor((t * 7 + i * 2.3) % 8);
        this._drawProp("stork" + f, x, y, .037 - .0022 * m, {
          night: this.nightAt(x, y),
          alpha: .95 * (1 - .8 * hiddenByName(x, y)) * Math.max(0, Math.min(1, (x - this.clearLeft) * 9))
        });
      }
      /* đàn thứ hai bay xa hơn, ngược chiều */
      if (this.storkHeight < 1) {
        const x0 = (t * .009 + .15 * L) % L - .8 - c.x * .12 * c.zoom;
        for (let i = 0; i < 6; i++) {
          const x = x0 + i * .026 + i % 2 * .006;
          const y = c.horizon + this.storkHeight * .66 + .011 * Math.abs(i - 2) + .008 * Math.sin(t * .27 + i);
          this._drawProp("stork" + Math.floor((t * 8 + i * 1.7) % 8), x, y, .019, {
            flip: true, night: this.nightAt(x, y), alpha: .72 * (1 - .9 * hiddenByName(x, y)) * Math.max(0, Math.min(1, (x - this.clearLeft) * 9))
          });
        }
      }
      if (this.lotus > .01 && this.carp) {
        this._drawNearShore(t);
        const h = this.startle;
        const since = h ? t - h.t0 : 99;
        const burst = since < 6 ? Math.min(1, since * 2.2) * Math.exp(-since * .55) : 0;
        for (const q of this.listFish(t)) {
          if (q.show < .02) {
            continue;
          }
          let { x, y } = q;
          if (burst > .002) {
            const dx = x - h.x;
            const dy = (y - h.y) * 2;
            const r = Math.hypot(dx, dy) + .02;
            const g = burst * .16 * Math.exp(-r * 1.6);
            x += dx / r * g;
            y += dy / r * g * .5;
          }
          const f = Math.floor((t * (3 + burst * 10) + q.i * 1.9) % 8);
          this._drawProp("carp" + f, x, y, q.h, { flip: q.toRight, night: this.nightAt(x, y), alpha: .86 * this.lotus * q.show, turn: (q.toRight ? 1 : -1) * q.tilt, shimmer: .6 });
        }
      }
      /* thuyền nan: một chiếc gần, một chiếc xa */
      if (this.activeBoat) {
        const b = this.activeBoat;
        const y = c.horizon - (b.y ?? .056) + .0016 * Math.sin(t * .9);
        const h = b.h;
        this._drawProp("boat", b.x, y, h, {
          night: this.nightAt(b.x, Math.min(y, c.horizon - .01)),
          alpha: b.alpha ?? 1,
          reflection: .004,
          turn: .012 * Math.sin(t * .7) + (b.turn || 0)
        });
      }
      for (const b of [ { v: .0052, y: .056, h: .080, x0: .62, p: 1.05 }, { v: -.0034, y: .028, h: .036, x0: .20, p: .6 } ]) {
        if (this.activeBoat && b.v > 0) {
          continue;
        }
        const LL = A + 1;
        let x = ((b.x0 * A + t * b.v - c.x * b.p) % LL + LL) % LL - .5;
        const y = c.horizon - b.y * c.zoom + .0016 * Math.sin(t * .9 + b.y * 90);
        const h = b.h * c.zoom;
        this._drawProp("boat", x, y, h, {
          flip: b.v < 0,
          night: this.nightAt(x, Math.min(y, c.horizon - .01)),
          reflection: .004,
          turn: .012 * Math.sin(t * .7 + b.y * 50)
        });
      }
      /* hoa đăng: việc đang chờ của từng cuốn */
      this.books.forEach((b, i) => {
        if (!b.pending || this.hideBookLanterns) {
          return;
        }
        const v = this.placeBook(i);
        const m = this.bookAlpha[i] ?? 1;
        if (!v.tile) {
          return;
        }
        const spots = [ [ -.196, .026, .056 ], [ -.140, .014, .036 ], [ -.236, .010, .028 ] ];
        spots.slice(0, b.pending === "error" ? 1 : 3).forEach(([dx, dy, h], j) => {
          const x = v.x + dx * v.scale * c.mountainHeight / .42 + .004 * Math.sin(t * .4 + j * 2 + i);
          const y = v.base - (dy + .018) * v.scale + .0018 * Math.sin(t * 1.1 + j + i);
          const flicker = b.pending === "error" ? .55 + .45 * (Math.sin(t * 7.3) * Math.sin(t * 2.1) > -.2 ? 1 : .2) : .93 + .07 * Math.sin(t * 3 + j * 2);
          this._drawProp("lantern", x, y - h * v.scale * .34, h * v.scale, {
            night: this.nightAt(x, Math.min(y, c.horizon - .01)),
            alpha: flicker * m * (1 - .35 * Math.min(1, v.away)),
            reflection: .002,
            turn: .03 * Math.sin(t * .6 + j)
          });
        });
      });
      this.extraLanterns.forEach((d, j) => {
        if (d.alpha <= .01) {
          return;
        }
        const x = d.x + .003 * Math.sin(t * .4 + j * 2);
        const y = c.horizon - d.y + .0016 * Math.sin(t * 1.1 + j);
        this._drawProp("lantern", x, y - d.h * .34, d.h, {
          night: this.nightAt(x, Math.min(y, c.horizon - .01)),
          alpha: d.alpha * (.93 + .07 * Math.sin(t * 3 + j * 2)),
          reflection: .002,
          turn: .03 * Math.sin(t * .6 + j),
          inked: d.inked ?? 1
        });
      });
      /* sen ở góc gần người xem */
      if (this.lotus > 0) {
        const y = -.055 - (c.zoom - 1) * .5 - (1 - this.lotus) * .3;
        for (const q of this.lotusSpots()) {
          const d = this.nightAt(q.x, .10);
          this._drawProp("lotus", q.x, y + .004 * Math.sin(t * .8), .255 * c.zoom, { night: d, alpha: q.show, turn: .020 * Math.sin(t * .5) + .009 * Math.sin(t * 1.3 + 1), inked: d > .5 ? .8 : 1, flip: this.lotusX !== null });
        }
      }
      if (this.night > .5 || this.turn) {
        /* đèn của nhà nổi và thuyền: quầng sáng ấm, bóng run dưới nước */
        for (const d of this.lamps || []) {
          const glow = d.alpha * this.nightAt(d.x, d.y) * (.90 + .10 * Math.sin(t * 3 + d.seed * 7));
          const r = Math.max(.026, d.h * .80);
          this._drawProp("firefly", d.x, d.y - r / 2, r, { alpha: glow, inked: -2 });
          this._drawProp("firefly", d.x, 2 * c.horizon - d.y - .085 * d.h - r, r * 1.5, { alpha: glow * .42, inked: -2, shimmer: 1 });
        }
        /* đèn trời bay lên chậm, lâu lâu một vệt sao băng */
        if (this.storkHeight < 1) {
          const u = t % 11 / .9;
          if (u < 1) {
            const round = Math.floor(t / 11);
            const x = this.clearLeft + (A - this.clearLeft) * (.30 + .62 * (round * .618 % 1)) - u * .26;
            const y = c.horizon + this.storkHeight + .03 - u * .11;
            this._drawProp("shooting_star", x, y, .034, { alpha: Math.sin(Math.PI * u) * this.nightAt(x, y) * (1 - hiddenByName(x, y)), inked: -2, turn: .40 });
          }
        }
        for (const [ x, y, h, alpha ] of this.storkHeight < 1 ? window.LandscapeProps.listSkyLanterns(this, t) : this.cornerLanterns) {
          this._drawProp("sky_lantern", x, y, h, { alpha: alpha * this.nightAt(x, y) * (1 - .85 * hiddenByName(x, y)), inked: -2 });
          this._drawProp("firefly", x, 2 * c.horizon - y - h, h * .9, { alpha: alpha * this.nightAt(x, y) * .30, inked: -2, shimmer: 1 });
        }
      }
      for (const d of window.LandscapeProps.listFireflies(this, this, t)) {
        this._drawProp("firefly", d.x, d.y - d.h / 2, d.h, { alpha: d.alpha, inked: -1 });
      }
    }
  }
  LandscapePainter.layoutFarRocks = layoutFarRocks;
  LandscapePainter.EYE_DISTANCE = EYE_DISTANCE;
  window.LandscapePainter = LandscapePainter;
})();
