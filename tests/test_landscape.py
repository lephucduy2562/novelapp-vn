"""Tranh Non nước (GĐ8c, 8c.1): vòng vẽ, hàm chạy cảnh và chỗ đổi sang tranh tĩnh.

Lớp vẽ ở đây là lớp giả; hình thật xem ở tests/landscape_kit.html.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = REPO_ROOT / "web"

HARNESS = r"""
const fs = require('fs'), vm = require('vm');
let now = 0, nextId = 1;
const frames = new Map(), listeners = {}, log = [], warnings = [], media = [];
const on = (type, fn) => (listeners[type] ||= []).push(fn);
class El {
  constructor() { this.hidden = false; this.set = new Set(); this.classList = { toggle: (c, v) => (v === undefined ? !this.set.has(c) : v) ? this.set.add(c) : this.set.delete(c), add: (c) => this.set.add(c) }; }
  setAttribute() {}
  before(el) { created.push(el); }
}
const created = [], canvas = new El();
canvas.hidden = true;
const root = { dataset: { theme: 'light', motion: 'on' } };
let observer = null;
const reduced = { matches: false, addEventListener: (_, fn) => media.push(fn) };
const newState = () => ({
  camera: { x: 0, zoom: 1, horizon: .4, anchorX: .5 }, books: [], flow: 1, waterSpeed: 1, quality: 1, coveredPart: 0,
  axisAngle: 0, darkness: 0, hasPendingTiles: false, ripples: [], draws: 0,
});
const win = {
  innerWidth: 1200, innerHeight: 800,
  matchMedia: () => reduced,
  addEventListener: on,
  LandscapePainter: class {
    constructor() { if (OPTIONS.noWebGl) throw new Error('không có WebGL'); Object.assign(this, newState()); painters.push(this); }
    draw() { if (this.fail) throw new Error('hỏng'); this.draws++; }
  },
  LandscapeStill: class {
    constructor(el, source) { Object.assign(this, newState(), { canvas: el, source, isStill: true }); stills.push(this); }
    draw() { this.draws++; }
  },
};
const painters = [], stills = [];
const doc = {
  hidden: false, documentElement: root, hasFocus: () => true, addEventListener: on,
  getElementById: () => canvas, createElement: () => new El(), querySelectorAll: () => [],
};
const context = {
  window: win, document: doc, performance: { now: () => now },
  console: { ...console, warn: (...a) => warnings.push(String(a[0])), error: (...a) => warnings.push(String(a[0])) },
  requestAnimationFrame: (fn) => { frames.set(nextId, fn); return nextId++; },
  cancelAnimationFrame: (id) => frames.delete(id),
  MutationObserver: class { constructor(fn) { observer = fn; } observe() {} },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('web/js/landscape_view.js', 'utf8'), context);
const V = win.LandscapeView;
const setRoot = (key, value) => { root.dataset[key] = value; observer([{ attributeName: 'data-' + key }]); };
/* chạy giả `seconds` giây ở 60 khung/giây, trả số lần trình duyệt gọi khung hình */
function run(seconds) {
  let called = 0;
  for (const end = now + seconds * 1000; now < end;) {
    now += 1000 / 60;
    const batch = [...frames.values()];
    frames.clear();
    batch.forEach((fn) => { called++; fn(now); });
  }
  return called;
}
function fire(type, extra = {}) {
  const e = { type, prevented: false, stopped: false, target: {}, preventDefault() { this.prevented = true; }, stopPropagation() { this.stopped = true; }, ...extra };
  (listeners[type] || []).forEach((fn) => fn(e));
  return e;
}
function play(name = 'a', seconds = 1, options) {
  const r = { steps: [], done: 0 };
  V.playTransition(name, seconds, (u) => r.steps.push(u), () => r.done++, options);
  return r;
}
"""


def _run(script: str, **options: bool) -> dict:
    env = {key: os.environ[key] for key in ("PATH", "SystemRoot") if key in os.environ}
    source = f"const OPTIONS = {json.dumps(options)};\n{HARNESS}\n{script}"
    proc = subprocess.run(
        ["node", "-e", source], cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", env=env, check=False
    )
    assert proc.returncode == 0, f"Node lỗi ({proc.returncode}):\n{proc.stderr}"
    return json.loads(proc.stdout.strip())


def test_landscape_does_nothing_until_a_screen_shows_it() -> None:
    r = _run("console.log(JSON.stringify({frames: run(1), painters: painters.length, hidden: canvas.hidden}))")
    assert r == {"frames": 0, "painters": 0, "hidden": True}


def test_transition_runs_from_zero_to_one_and_finishes_once() -> None:
    r = _run("V.show(); const r = play('a', 1); run(2); console.log(JSON.stringify(r))")
    assert r["steps"][0] == 0
    assert r["steps"][-1] == 1
    assert r["steps"].count(1) == 1
    assert r["steps"] == sorted(r["steps"])
    assert len(r["steps"]) > 40
    assert r["done"] == 1


@pytest.mark.parametrize(
    "setup",
    [
        "V.show(); setRoot('motion', 'off');",
        "V.show(); reduced.matches = true;",
        "V.show(); painters[0].lost = true;",
        "",
    ],
    ids=["effects_off", "reduced_motion", "graphics_lost", "not_shown"],
)
def test_transition_goes_straight_to_the_end_when_nothing_can_move(setup: str) -> None:
    script = setup or "V.show(); V.hide();"
    r = _run(script + "const r = play('a', 5); console.log(JSON.stringify(r))")
    assert r == {"steps": [1], "done": 1}


@pytest.mark.parametrize(
    "interrupt",
    [
        "fire('pointerdown');",
        "fire('keydown', {key: 'x'});",
        "setRoot('motion', 'off');",
        "reduced.matches = true; media.forEach((fn) => fn());",
        "painters[0].lost = true; painters[0].onLostChange();",
        "painters[0].fail = true; run(.1);",
        "V.hide();",
    ],
    ids=["mouse", "key", "effects_off", "reduced_motion", "graphics_lost", "draw_error", "hide"],
)
def test_interrupted_transition_lands_on_its_end_once(interrupt: str) -> None:
    r = _run(f"V.show(); const r = play('a', 5); run(1); {interrupt} run(6); console.log(JSON.stringify(r))")
    assert r["steps"][-1] == 1
    assert r["steps"].count(1) == 1
    assert max(r["steps"][:-1]) < 0.3
    assert r["done"] == 1


def test_hiding_also_finishes_the_scene_started_by_the_previous_one() -> None:
    r = _run(
        """
        V.show(); let done = 0; const steps = [];
        V.playTransition('a', 2, () => {}, () => V.playTransition('b', 2, (u) => steps.push(u), () => done++));
        run(1); V.hide(); const atHide = [done, V.isPlaying(), canvas.hidden]; V.show(); run(3);
        console.log(JSON.stringify({atHide, done, steps}))
        """
    )
    assert r == {"atHide": [1, False, True], "done": 1, "steps": [1]}


def test_showing_again_from_done_keeps_the_picture_visible() -> None:
    r = _run(
        """
        V.show(); V.playTransition('a', 2, () => {}, () => V.show()); run(1); V.hide(); const n = V.drawCount(); run(1);
        console.log(JSON.stringify({hidden: canvas.hidden, draws: V.drawCount() > n}))
        """
    )
    assert r == {"hidden": False, "draws": True}


def test_a_failing_done_does_not_freeze_the_other_scenes() -> None:
    r = _run(
        """
        V.show(); const other = play('b', 1);
        V.playTransition('a', .3, () => {}, () => { throw new Error('hỏng'); }); run(2);
        console.log(JSON.stringify({done: other.done, playing: V.isPlaying(), warned: warnings.length}))
        """
    )
    assert r == {"done": 1, "playing": False, "warned": 1}


def test_a_scene_ended_by_another_one_does_not_step_again() -> None:
    r = _run(
        """
        const out = {};
        for (const [name, stop] of [['hide', () => V.hide()], ['finish', () => V.finishTransitions()], ['drop', () => V.dropTransition('b')]]) {
          V.show(); const steps = []; let atStop = -1;
          V.playTransition('a', .5, () => {}, () => { stop(); atStop = steps.length; });
          V.playTransition('b', 2, (u) => steps.push(u)); run(3);
          out[name] = [steps.length - atStop, steps.at(-1) === 1];
        }
        console.log(JSON.stringify(out))
        """
    )
    assert r == {"hide": [0, True], "finish": [0, True], "drop": [0, False]}


LAYERS = r"""
for (const name of ['mountain', 'props', 'painter', 'still']) {
  vm.runInContext(fs.readFileSync(`web/js/landscape_${name}.js`, 'utf8'), context);
}
const rect = { getBoundingClientRect: () => ({ width: 1200, height: 800 }) };
const makeLayer = (Class, extra) => Object.assign(Object.create(Class.prototype), {
  canvas: rect, tiles: new Map(), camera: { x: 0, zoom: 1, horizon: .4, anchorX: .5, mountainHeight: .4, gap: .7 }, ...extra,
});
const book = { id: 'b', seed: 1690, chapterCount: 182, plannedCount: 300, actCount: 6, pending: '', offset: 0 };
"""


def test_layers_know_size_and_summit_before_the_first_draw() -> None:
    """Màn vừa mở đặt tranh ngay, chưa có khung hình nào: hai lớp vẽ phải trả cùng một chỗ đứng."""
    r = _run(
        LAYERS
        + """
        const M = win.LandscapeMountain, real = makeLayer(win.LandscapePainter, {books: [book]});
        const source = makeLayer(win.LandscapePainter, {books: [book]});
        source.camera = {...source.camera, zoom: 1.5};
        const alone = makeLayer(win.LandscapeStill, {books: [book]});
        const standIn = makeLayer(win.LandscapeStill, {books: [], source});
        const a = real.placeBook(0), want = Math.max(...M.layoutBookPeaks(book).peaks.filter((n) => !n.sketch).map((n) => n.y + n.h));
        real.tiles.set('b', {signature: 'cũ', top: .1});
        console.log(JSON.stringify({
          aspect: real.aspect, summit: a.summit === want, notDefault: a.summit !== .6,
          oldTile: real.placeBook(0).summit === want,
          same: JSON.stringify(a) === JSON.stringify(alone.placeBook(0)),
          standIn: JSON.stringify(source.placeBook(0)) === JSON.stringify(standIn.placeBook(0)),
        }))
        """
    )
    assert r == {"aspect": 1.5, "summit": True, "notDefault": True, "oldTile": True, "same": True, "standIn": True}


def test_modifier_keys_and_the_very_first_moment_do_not_skip() -> None:
    r = _run(
        """
        V.show(); const r = play('a', 5);
        fire('pointerdown'); const early = r.done;
        run(1); ['Shift', 'Control', 'Alt', 'Meta'].forEach((key) => fire('keydown', {key}));
        console.log(JSON.stringify({early, later: r.done}))
        """
    )
    assert r == {"early": 0, "later": 0}


def test_click_that_skips_a_blocking_scene_does_not_press_the_button_below() -> None:
    r = _run(
        """
        V.show(); play('a', 5, {blocking: true}); run(1);
        const down = fire('pointerdown'), click = fire('click'), next = fire('click');
        play('b', 5); run(1);
        const plainDown = fire('pointerdown'), plainClick = fire('click');
        console.log(JSON.stringify([down, click, next, plainDown, plainClick].map((e) => e.stopped)))
        """
    )
    assert r == [True, True, False, False, False]


def test_same_name_replaces_and_done_can_start_the_next_scene() -> None:
    r = _run(
        """
        V.show(); const first = play('a', 5); run(.5); const second = play('a', .5); run(1);
        let chained = 0;
        V.playTransition('b', .2, () => {}, () => V.playTransition('c', .2, () => {}, () => chained++)); run(1);
        console.log(JSON.stringify({first: first.done, second: second.done, chained, playing: V.isPlaying()}))
        """
    )
    assert r == {"first": 0, "second": 1, "chained": 1, "playing": False}


def test_a_scene_that_throws_still_finishes() -> None:
    r = _run(
        """
        V.show(); let done = 0;
        V.playTransition('a', 5, (u) => { if (u > .1) throw new Error('hỏng'); }, () => done++); run(2);
        console.log(JSON.stringify({done, playing: V.isPlaying()}))
        """
    )
    assert r == {"done": 1, "playing": False}


def test_idle_landscape_really_stops_and_wakes_up_again() -> None:
    r = _run(
        """
        V.show({restAfter: 2}); run(20);
        const resting = V.isResting(), count = V.drawCount(), idleFrames = run(10), idleDraws = V.drawCount() - count;
        fire('pointermove', {clientX: 10, clientY: 10}); run(1); const awake = V.drawCount() - count;
        console.log(JSON.stringify({resting, idleFrames, idleDraws, awake}))
        """
    )
    assert r["resting"] is True
    assert r["idleFrames"] == 0
    assert r["idleDraws"] == 0
    assert r["awake"] > 20


def test_ripples_fade_before_resting_and_never_freeze_on_a_still_picture() -> None:
    r = _run(
        """
        V.show({restAfter: 1}); const p = painters[0];
        p.ripples = [{}]; run(8); const waiting = V.isResting(); p.ripples = []; run(6); const rested = V.isResting();
        p.ripples = [{}]; p.lost = true; p.onLostChange(); run(.5); const afterLoss = p.ripples.length;
        p.lost = false; p.onLostChange(); run(.5); setRoot('motion', 'off'); p.ripples = [{}]; V.requestDraw(); run(.5);
        console.log(JSON.stringify({waiting, rested, afterLoss, effectsOff: p.ripples.length}))
        """
    )
    assert r == {"waiting": False, "rested": True, "afterLoss": 0, "effectsOff": 0}


def test_hidden_window_stops_drawing_and_scene_continues_on_return() -> None:
    r = _run(
        """
        V.show(); const r = play('a', 2); run(.5);
        doc.hidden = true; fire('visibilitychange'); const hiddenFrames = run(5), before = r.done;
        doc.hidden = false; fire('visibilitychange'); run(3);
        console.log(JSON.stringify({hiddenFrames, before, after: r.done}))
        """
    )
    assert r == {"hiddenFrames": 0, "before": 0, "after": 1}


def test_lost_graphics_card_swaps_to_still_and_back() -> None:
    r = _run(
        """
        V.show(); run(1); const p = painters[0];
        p.lost = true; p.onLostChange(); run(1);
        const lost = [V.usesStill(), stills.length, stills[0].source === p, stills[0].draws > 0, stills[0].canvas.hidden, V.layer() === stills[0]];
        p.lost = false; p.onLostChange(); const n = p.draws; run(1);
        const back = [V.usesStill(), stills[0].canvas.hidden, p.draws > n, V.layer() === p, V.state() === p];
        console.log(JSON.stringify({lost, back}))
        """
    )
    assert r["lost"] == [True, 1, True, True, False, True]
    assert r["back"] == [False, True, True, True, True]


def test_real_picture_is_visible_whenever_it_is_the_one_drawing() -> None:
    r = _run(
        """
        const seen = [], look = () => seen.push(!canvas.hidden && !canvas.set.has('is-replaced'));
        V.show(); look(); run(1); look(); V.hide(); look(); V.show(); look();
        painters[0].lost = true; painters[0].onLostChange(); look();
        painters[0].lost = false; painters[0].onLostChange(); look();
        console.log(JSON.stringify(seen))
        """
    )
    assert r == [True, True, False, True, False, True]


def test_one_hitch_keeps_the_picture_sharp_but_a_slow_machine_lowers_it() -> None:
    r = _run(
        """
        V.show(); play('a', 60); run(2); now += 190; run(2); const hitch = painters[0].quality;
        for (let i = 0; i < 80; i++) { now += 40; run(.01); }
        console.log(JSON.stringify({hitch, slow: painters[0].quality}))
        """
    )
    assert r["hitch"] == 1
    assert r["slow"] < 1


def test_machine_without_webgl_uses_the_still_picture() -> None:
    r = _run(
        """
        V.show(); run(1); const n = V.drawCount(); const idle = run(5); setRoot('theme', 'dark'); run(.2);
        console.log(JSON.stringify({still: V.usesStill(), count: stills.length, idle, idleDraws: V.drawCount() - n, dark: V.state().darkness}))
        """,
        noWebGl=True,
    )
    assert r["still"] is True
    assert r["count"] == 1
    assert r["idle"] == 0
    assert r["dark"] == 1


def test_theme_turn_always_goes_forward_and_ends_on_the_right_side() -> None:
    r = _run(
        """
        V.show(); const p = painters[0], out = [];
        setRoot('theme', 'dark'); run(.8); const middle = p.axisAngle; run(2); out.push([p.axisAngle, p.darkness]);
        setRoot('theme', 'light'); run(.8); const second = p.axisAngle; run(2); out.push([p.axisAngle, p.darkness]);
        console.log(JSON.stringify({middle, second, out}))
        """
    )
    assert 0 < r["middle"] < 1
    assert 1 < r["second"] < 2
    assert r["out"] == [[1, 1], [0, 0]]


def test_only_the_view_file_runs_a_frame_loop() -> None:
    """Cảnh động của tranh chỉ chạy qua playTransition; hai lớp vẽ không tự lập vòng vẽ."""
    for name in ("mountain", "props", "painter"):
        text = (WEB_DIR / "js" / f"landscape_{name}.js").read_text(encoding="utf-8")
        assert not re.search(r"requestAnimationFrame|setInterval", text), name


def test_index_loads_landscape_before_app_and_keeps_it_hidden() -> None:
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    order = [html.index(f"js/landscape_{n}.js") for n in ("mountain", "props", "painter", "still", "view")]
    assert order == sorted(order)
    assert order[-1] < html.index("js/app.js")
    assert '<canvas id="landscape" aria-hidden="true" hidden></canvas>' in html
