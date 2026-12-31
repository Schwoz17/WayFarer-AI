// Unit tests for the phone-only safety logic: node --test web/tests/
// Ported from tests/test_logic.py so v1 (laptop) and v2 (phone) behave the same.
import test from "node:test";
import assert from "node:assert/strict";
import { sideOf, corridorBounds, corridorOverlap, inCorridor, isHeadLevel, boxIou, depthHazards, boxCloseness,
  IoUTracker, hazardsFromFrame, summarise } from "../js/hazards.js";
import { AlertPolicy, Cooldown, Stillness, phrase, sanitizeSpeech, SAFE_REPLACEMENT } from "../js/alerts.js";
import { t, describe, PHRASES, CORE_KEYS } from "../js/phrases.js";
import { makeConfig, DEFAULTS } from "../js/config.js";
import { createDemoDetector } from "../js/detector.js";
import { EvalLog } from "../js/evallog.js";

const W = 640, H = 480;

// Synthetic disparity map: floor gets closer towards the bottom (like a chest camera sees it).
function floorDisp(w = 160, h = 120) {
  const data = new Float32Array(w * h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) data[y * w + x] = 0.2 + 0.8 * (y / (h - 1));
  return { data, w, h };
}
function fill(d, x0, x1, y0, y1, v) { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) d.data[y * d.w + x] = v; }

test("side of frame: thirds", () => {
  assert.equal(sideOf(10, W), "left"); assert.equal(sideOf(320, W), "centre"); assert.equal(sideOf(630, W), "right");
});
test("corridor is the centre third", () => {
  const [a, b] = corridorBounds(W); assert.ok(Math.abs(a - W / 3) < 1e-6 && Math.abs(b - (2 * W) / 3) < 1e-6);
});
test("corridor overlap and in-corridor", () => {
  assert.equal(corridorOverlap([0, 0, 100, 100], W), 0);
  assert.ok(corridorOverlap([200, 0, 440, 100], W) > 0.99);
  assert.ok(inCorridor([300, 0, 340, 100], W)); assert.ok(!inCorridor([0, 0, 200, 100], W));
});
test("head-level band", () => {
  assert.ok(isHeadLevel([0, 0, 10, 100], H)); assert.ok(!isHeadLevel([0, 0, 10, 400], H)); assert.ok(!isHeadLevel([0, 200, 10, 260], H));
});
test("IoU", () => {
  assert.equal(boxIou([0, 0, 10, 10], [0, 0, 10, 10]), 1); assert.equal(boxIou([0, 0, 10, 10], [20, 20, 30, 30]), 0);
});

test("depth: clear corridor gives no hazard", () => { assert.deepEqual(depthHazards(floorDisp()), []); });
test("depth: something hanging at head height", () => {
  const d = floorDisp(); fill(d, 70, 90, 0, 25, 1.2);
  const ev = depthHazards(d); assert.ok(ev.some((e) => e.kind === "head" && e.urgency === 3));
});
test("depth: mid-band obstacle (wall, door, pole)", () => {
  const d = floorDisp(); fill(d, 55, 105, 40, 70, 1.3);
  assert.ok(depthHazards(d).some((e) => e.kind === "obstacle"));
});
test("depth: near object outside the corridor is ignored", () => {
  const d = floorDisp(); fill(d, 0, 30, 0, 80, 1.5); assert.deepEqual(depthHazards(d), []);
});
test("depth: far object in corridor is ignored", () => {
  const d = floorDisp(); fill(d, 60, 100, 0, 40, 0.3); assert.deepEqual(depthHazards(d), []);
});
test("depth: degenerate inputs", () => {
  assert.deepEqual(depthHazards(null), []);
  assert.deepEqual(depthHazards({ data: new Float32Array(4), w: 2, h: 2 }), []);
});
test("box closeness against floor reference", () => {
  const d = floorDisp(); fill(d, 60, 100, 30, 70, 1.2);
  const c = boxCloseness(d, [240, 120, 400, 280], W, H); assert.ok(c > 0.9);
});

test("tracker keeps identity and flags approaching", () => {
  const tr = new IoUTracker(); let pairs;
  for (let i = 0; i < 8; i++) { const s = 40 + i * 12; pairs = tr.update([{ cls: "person", box: [300 - s, 240 - s, 300 + s, 240 + s] }], i * 0.125); }
  assert.equal(pairs[0][1].id, 1); assert.ok(pairs[0][1].approaching());
});
test("tracker: static box is not approaching", () => {
  const tr = new IoUTracker(); let p;
  for (let i = 0; i < 8; i++) p = tr.update([{ cls: "chair", box: [100, 100, 200, 200] }], i * 0.125);
  assert.ok(!p[0][1].approaching());
});
test("tracker: receding is not approaching", () => {
  const tr = new IoUTracker(); let p;
  for (let i = 0; i < 8; i++) { const s = 120 - i * 10; p = tr.update([{ cls: "person", box: [300 - s, 240 - s, 300 + s, 240 + s] }], i * 0.125); }
  assert.ok(!p[0][1].approaching());
});
test("tracker: different class gets a new track, old tracks expire", () => {
  const tr = new IoUTracker();
  tr.update([{ cls: "person", box: [0, 0, 100, 100] }], 0);
  const p = tr.update([{ cls: "dog", box: [0, 0, 100, 100] }], 0.1);
  assert.equal(p[0][1].id, 2);
  tr.update([], 5); assert.equal(tr.tracks.size, 0);
});

function run(seq) {   // seq: array of [t, dets]
  const tr = new IoUTracker(); let ev = [];
  for (const [ts, dets] of seq) ev = hazardsFromFrame(tr.update(dets, ts), null, W, H);
  return ev;
}
test("hazard: person approaching from the left", () => {
  const seq = [...Array(10).keys()].map((i) => { const s = 0.15 + 0.035 * i; return [i * 0.125, [{ cls: "person", box: [W * (0.3 - s / 3), H * (0.5 - s), W * (0.3 + s / 2), H * 0.95] }]]; });
  const ev = run(seq); assert.ok(ev.some((e) => e.kind === "person" && e.approaching));
});
test("hazard: chair near in the corridor", () => {
  const ev = run([[0, [{ cls: "chair", box: [W * 0.38, H * 0.35, W * 0.62, H * 0.98] }]]]);
  assert.equal(ev[0].kind, "chair"); assert.equal(ev[0].side, "centre");
});
test("hazard: small far chair ignored; chair outside corridor ignored", () => {
  assert.deepEqual(run([[0, [{ cls: "chair", box: [300, 200, 340, 240] }]]]), []);
  assert.deepEqual(run([[0, [{ cls: "chair", box: [0, 100, 150, 470] }]]]), []);
});
test("hazard: hanging bag is head level", () => {
  const ev = run([[0, [{ cls: "backpack", box: [W * 0.42, 0, W * 0.58, H * 0.22] }]]]);
  assert.equal(ev[0].kind, "head"); assert.equal(ev[0].urgency, 3);
});
test("hazard: parked car gives no alert; irrelevant class ignored", () => {
  const seq = [...Array(8).keys()].map((i) => [i * 0.125, [{ cls: "car", box: [500, 200, 620, 300] }]]);
  assert.deepEqual(run(seq), []);
  assert.deepEqual(run([[0, [{ cls: "banana", box: [200, 100, 440, 470] }]]]), []);
});
test("hazard: depth obstacle de-duplicated when the object is named", () => {
  const d = floorDisp(); fill(d, 55, 105, 40, 70, 1.3);
  const tr = new IoUTracker();
  const ev = hazardsFromFrame(tr.update([{ cls: "chair", box: [W * 0.38, H * 0.35, W * 0.62, H * 0.98] }], 0), d, W, H);
  assert.ok(ev.some((e) => e.kind === "chair")); assert.ok(!ev.some((e) => e.kind === "obstacle"));
});

test("cooldown: one alert per object per 3 s", () => {
  const c = new Cooldown(3); assert.ok(c.ready("a", 0)); c.mark("a", 0); assert.ok(!c.ready("a", 2.9)); assert.ok(c.ready("a", 3.0));
});
test("policy: cooldown, most urgent first, escalation", () => {
  const pol = new AlertPolicy(3);
  const a = { kind: "chair", side: "centre", urgency: 2, key: "k1" }, b = { kind: "head", side: "centre", urgency: 3, key: "k2" };
  assert.equal(pol.filter([a, b], 0)[0].kind, "head");
  assert.equal(pol.filter([a], 1).length, 1);
  assert.equal(pol.filter([a], 2).length, 0);
  assert.equal(pol.filter([{ ...a, urgency: 3, approaching: true }], 2.5).length, 1);   // escalated
});
test("policy: static objects muted while standing still, approaching never muted", () => {
  const pol = new AlertPolicy(3);
  assert.equal(pol.filter([{ kind: "chair", side: "centre", urgency: 2, key: "c" }], 0, true).length, 0);
  assert.equal(pol.filter([{ kind: "person", side: "left", urgency: 3, key: "p", approaching: true }], 0, true).length, 1);
});
test("stillness from step count", () => {
  const s = new Stillness(4); assert.ok(!s.stationary(0)); s.update(10, 0); assert.ok(!s.stationary(3)); assert.ok(s.stationary(4.1));
  s.update(11, 5); assert.ok(!s.stationary(6));
});
test("phrases are short and localised", () => {
  assert.equal(phrase({ kind: "person", side: "left", approaching: true }), "Person approaching, left");
  assert.equal(phrase({ kind: "chair", side: "centre" }), "Chair ahead");
  assert.equal(phrase({ kind: "head", side: "centre" }, "fr"), "Obstacle à hauteur de tête devant");
  assert.equal(phrase({ kind: "zebra", side: "right" }, "xx"), "Obstacle, right");
  for (const lang of Object.keys(PHRASES)) assert.ok(phrase({ kind: "person", side: "left", approaching: true }, lang).split(" ").length <= 6);
});
for (const text of ["It is safe to cross now.", "You're totally clear to cross the road", "ok to cross", "Vous pouvez traverser."]) {
  test(`never says safe to cross: ${text}`, () => {
    const out = sanitizeSpeech(text); assert.ok(out.includes(SAFE_REPLACEMENT)); assert.ok(!/safe to cross now|clear to cross|ok to cross|pouvez traverser/i.test(out));
  });
}
test("sanitize leaves normal speech", () => { assert.equal(sanitizeSpeech("Chair ahead."), "Chair ahead."); });
test("every language has every phrase", () => {
  for (const [lang, table] of Object.entries(PHRASES)) for (const k of CORE_KEYS) assert.ok(table[k], `${lang}.${k}`);
});
test("describe what's ahead, nearest first, fallback to English", () => {
  const items = summarise([{ cls: "person", box: [0, 200, 100, 300] }, { cls: "chair", box: [280, 100, 360, 470] }, { cls: "banana", box: [0, 0, 1, 1] }], W, H);
  assert.equal(describe(items), "I can see chair ahead and person left.");
  assert.equal(describe([]), "I don't see anything close in front of you.");
  assert.equal(t("guide_lost", "zz"), "Guide lost, please stop.");
});
test("config overrides from the address bar", () => {
  const c = makeConfig("?HEAD_MIN_COVER=0.25&DEPTH_ENABLED=0&BOGUS=1&ALERT_COOLDOWN_S=abc");
  assert.equal(c.HEAD_MIN_COVER, 0.25); assert.equal(c.DEPTH_ENABLED, false); assert.equal(c.ALERT_COOLDOWN_S, DEFAULTS.ALERT_COOLDOWN_S);
  assert.ok(!("BOGUS" in c));
});
test("demo detector cycle produces the four scripted hazards", () => {
  globalThis.performance ??= { now: () => Date.now() };
  const det = createDemoDetector(W, H), t0 = performance.now(), tr = new IoUTracker(), pol = new AlertPolicy(3);
  const kinds = new Set();
  for (let i = 0; i < 300; i++) {
    const ms = t0 + i * 100, dets = det.detect(null, ms);
    for (const e of pol.filter(hazardsFromFrame(tr.update(dets, ms / 1000), null, W, H), ms / 1000)) kinds.add(e.kind);
  }
  for (const k of ["person", "chair", "head", "car"]) assert.ok(kinds.has(k), k);
});
test("eval log: CSV and latency stats", () => {
  const log = new EvalLog();
  [100, 300, 200].forEach((ms) => log.add({ type: "alert", kind: "chair", latency_ms: ms, text: 'Chair, "ahead"' }));
  assert.equal(log.stats().medianLatency, 200);
  assert.ok(log.toCSV().split("\n")[1].includes('"Chair, ""ahead"""'));
});
