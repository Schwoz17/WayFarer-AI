// Tests for naming (vocab.js) and stairs / drop-offs (stairs.js): node --test web/tests/*.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { VOCAB, promptList, classify, confidentName, normalise, CROPS } from "../js/vocab.js";
import { rowProfile, fitFloor, analyseBand, stairsFromDepth, StairGuide } from "../js/stairs.js";
import { LABELS, PHRASES, stairText, CORE_KEYS, NAV_SAFETY_KEYS } from "../js/phrases.js";

// ---------- naming ----------
function fakeVocab(dim = 64) {
  const prompts = promptList(), keys = [...new Set(prompts.map((p) => p.key))];
  const vec = (k) => { const v = new Float32Array(dim); v[keys.indexOf(k) % dim] = 1; v[(keys.indexOf(k) * 7 + 3) % dim] += 0.5; return normalise(v); };
  const data = new Float32Array(prompts.length * dim);
  prompts.forEach((p, i) => data.set(vec(p.key), i * dim));
  return { vocab: { dim, keys: prompts.map((p) => p.key), data }, vec };
}
test("naming: the image closest to 'dustbin' is named dustbin", () => {
  const { vocab, vec } = fakeVocab();
  const ranked = classify(vec("dustbin"), vocab);
  assert.equal(ranked[0].key, "dustbin"); assert.ok(ranked[0].p > 0.9);
  assert.equal(confidentName(ranked), "dustbin");
});
test("naming: background (empty floor) is never spoken as a name", () => {
  const { vocab, vec } = fakeVocab();
  assert.equal(confidentName(classify(vec("floor"), vocab)), null);
});
test("naming: no clear winner gives no name", () => {
  assert.equal(confidentName([{ key: "pole", p: 0.38 }, { key: "tree", p: 0.33 }]), null);
  assert.equal(confidentName([{ key: "pole", p: 0.5 }, { key: "tree", p: 0.45 }]), null);
  assert.equal(confidentName([]), null);
});
test("naming: every name and every stair phrase exists in every language", () => {
  for (const lang of Object.keys(LABELS)) for (const k of Object.keys(VOCAB)) if (VOCAB[k].kind !== "background") assert.ok(LABELS[lang][k], `${lang}.${k}`);
  for (const lang of Object.keys(PHRASES)) for (const k of [...CORE_KEYS, ...NAV_SAFETY_KEYS]) assert.ok(PHRASES[lang][k], `${lang}.${k}`);
});
test("naming: prompt list is stable and crops are inside the frame", () => {
  const p = promptList(); assert.ok(p.length > 60); assert.ok(p.every((x) => x.text.startsWith("a photo of ")));
  for (const [x0, y0, x1, y1] of Object.values(CROPS)) assert.ok(0 <= x0 && x0 < x1 && x1 <= 1 && 0 <= y0 && y0 < y1 && y1 <= 1);
});

// ---------- stairs geometry ----------
const W = 120, H = 120, HORIZON = 0.2 * H;
const flat = (y) => Math.max(0, (y - HORIZON) / (H - HORIZON));      // ground-plane disparity, linear in rows
function makeDisp(f, x0f = 0, x1f = 1) {
  const data = new Float32Array(W * H);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) data[y * W + x] = x >= x0f * W && x < x1f * W ? f(y) : flat(y);
  return { data, w: W, h: H };
}
const dropAt = (row) => (y) => (y < row * H ? 0.45 * flat(y) : flat(y));
function stairsUp(y) {                       // rising steps from row 0.8H up to 0.25H
  const y0 = 0.8 * H, stepH = 6;
  if (y >= y0 || y < 0.25 * H) return flat(y);
  let v = flat(y0);
  for (let yy = y0 - 1; yy >= y; yy--) { const inStep = (y0 - 1 - yy) % stepH; if (inStep >= stepH / 2) v -= 0.004; }  // treads recede, risers flat
  return v;
}
const wall = (y) => (y < 0.8 * H && y >= 0.15 * H ? flat(0.8 * H) : flat(y));

test("stairs: flat floor fits a line and shows nothing", () => {
  const d = makeDisp(flat);
  assert.ok(fitFloor(rowProfile(d, 1 / 3, 2 / 3)).a > 0);
  assert.equal(stairsFromDepth(d), null);
});
test("stairs: sudden drop far ahead = down, not yet near", () => {
  const r = stairsFromDepth(makeDisp(dropAt(0.45)));
  assert.equal(r.kind, "down"); assert.equal(r.side, "centre"); assert.ok(!r.near); assert.ok(Math.abs(r.row - 0.45) < 0.05);
});
test("stairs: drop right in front = near", () => {
  const r = stairsFromDepth(makeDisp(dropAt(0.72)));
  assert.equal(r.kind, "down"); assert.ok(r.near);
});
test("stairs: rising steps = up with staircase texture", () => {
  const r = stairsFromDepth(makeDisp(stairsUp));
  assert.equal(r.kind, "up"); assert.ok(r.texture);
});
test("stairs: a wall is not stairs (it does not recede)", () => {
  assert.equal(analyseBand(rowProfile(makeDisp(wall), 1 / 3, 2 / 3)).kind, null);
});
test("stairs: steps on the left are reported on the left", () => {
  const r = stairsFromDepth(makeDisp(stairsUp, 0, 1 / 3));
  assert.equal(r.kind, "up"); assert.equal(r.side, "left");
});
test("stairs: camera pointing at the sky (no floor) gives nothing", () => {
  assert.equal(stairsFromDepth({ data: new Float32Array(W * H).fill(0.1), w: W, h: H }), null);
  assert.equal(stairsFromDepth(null), null);
});

// ---------- stair guidance ----------
const up = (o = {}) => ({ kind: "up", side: "centre", row: 0.4, near: false, texture: true, ...o });
const nm = (key, p = 0.7) => ({ key, p });
const keys = (outs) => outs.map((o) => o.key);

test("guide: up stairs seen, aligned, edge, climbing, end", () => {
  const g = new StairGuide();
  assert.deepEqual(keys(g.update({ t: 0, geo: up(), name: nm("stairs_up"), steps: 10 })), []);
  const seen = g.update({ t: 0.5, geo: up(), name: nm("stairs_up"), steps: 11 });
  assert.deepEqual(keys(seen), ["stairs_up_seen"]); assert.equal(seen[0].prio, "guide");
  assert.deepEqual(keys(g.update({ t: 1, geo: up({ side: "left" }), name: nm("stairs_up"), steps: 12 })), []);
  assert.deepEqual(keys(g.update({ t: 3.6, geo: up({ side: "left" }), name: nm("stairs_up"), steps: 13 })), ["stairs_turn"]);
  assert.deepEqual(keys(g.update({ t: 4, geo: up({ near: true }), name: nm("stairs_up"), steps: 14 })), ["stairs_up_edge"]);
  assert.deepEqual(keys(g.update({ t: 6, geo: up({ near: true }), name: nm("stairs_up"), steps: 14 })), []);   // waiting at the edge
  assert.deepEqual(keys(g.update({ t: 7, geo: up({ near: true }), name: nm("stairs_up"), steps: 16 })), ["stairs_up_on"]);
  assert.deepEqual(keys(g.update({ t: 12.1, geo: up({ near: true }), name: nm("stairs_up"), steps: 22 })), ["stairs_up_on"]);  // never silent
  assert.deepEqual(keys(g.update({ t: 13, geo: null, name: nm("floor"), steps: 24 })), []);
  assert.deepEqual(keys(g.update({ t: 15, geo: null, name: nm("floor"), steps: 26 })), ["stairs_end"]);
  assert.equal(g.state, "idle");
  assert.deepEqual(keys(g.update({ t: 16, geo: up(), name: nm("stairs_up") })), []);   // cooldown after the end
});
test("guide: stairs down is an alert, and the edge says stop", () => {
  const g = new StairGuide(), down = (o = {}) => ({ kind: "down", side: "centre", row: 0.5, near: false, texture: false, ...o });
  g.update({ t: 0, geo: down(), name: nm("stairs_down") });
  const seen = g.update({ t: 0.4, geo: down(), name: nm("stairs_down") });
  assert.deepEqual(keys(seen), ["stairs_down_seen"]); assert.equal(seen[0].prio, "alert");
  const edge = g.update({ t: 1, geo: down({ near: true }), name: nm("stairs_down") });
  assert.ok(keys(edge).includes("stairs_down_edge")); assert.equal(edge.find((o) => o.key === "stairs_down_edge").prio, "alert");
});
test("guide: a near drop-off alerts at once, named when known (gutter)", () => {
  const g = new StairGuide();
  const out = g.update({ t: 0, geo: { kind: "down", side: "centre", row: 0.7, near: true }, name: nm("gutter", 0.6) });
  assert.deepEqual(keys(out), ["drop_gutter"]); assert.equal(out[0].prio, "alert");
  assert.deepEqual(keys(g.update({ t: 1, geo: { kind: "down", side: "centre", row: 0.7, near: true }, name: null })), []);   // not repeated within 4 s
  const g2 = new StairGuide();
  assert.deepEqual(keys(g2.update({ t: 0, geo: { kind: "down", side: "centre", row: 0.7, near: true }, name: null })), ["drop_ahead"]);
});
test("guide: confirmed stairs down right in front -> one 'stop, stairs' alert, no extra drop alert", () => {
  const g = new StairGuide(), d = { kind: "down", side: "centre", row: 0.7, near: true };
  const a = g.update({ t: 0, geo: d, name: nm("stairs_down") });
  const b = g.update({ t: 0.4, geo: d, name: nm("stairs_down") });
  assert.deepEqual([...keys(a), ...keys(b)], ["stairs_down_edge"]);
});
test("guide: depth and naming disagree -> not sure, never guesses a direction", () => {
  const g = new StairGuide();
  g.update({ t: 0, geo: up(), name: nm("stairs_down") });
  const out = g.update({ t: 0.5, geo: up(), name: nm("stairs_down") });
  assert.deepEqual(keys(out), ["stairs_unsure"]); assert.equal(out[0].prio, "alert");
});
test("guide: stairs lost while approaching -> stop and turn slowly", () => {
  const g = new StairGuide();
  g.update({ t: 0, geo: up(), name: nm("stairs_up") }); g.update({ t: 0.5, geo: up(), name: nm("stairs_up") });
  assert.deepEqual(keys(g.update({ t: 5, geo: null, name: nm("floor") })), ["stairs_lost"]);
});
test("guide: naming alone (no depth) can confirm stairs when confident", () => {
  const g = new StairGuide();
  g.update({ t: 0, name: nm("stairs_up", 0.65) });
  assert.deepEqual(keys(g.update({ t: 0.6, name: nm("stairs_up", 0.65) })), ["stairs_up_seen"]);
  const g2 = new StairGuide();   // weak name alone is not enough
  g2.update({ t: 0, name: nm("stairs_up", 0.5) });
  assert.deepEqual(keys(g2.update({ t: 0.6, name: nm("stairs_up", 0.5) })), []);
});
test("guide phrases read naturally", () => {
  assert.equal(stairText({ key: "stairs_up_seen", vars: { side: "left" } }), "Stairs going up, on your left. Walk slowly.");
  assert.equal(stairText({ key: "stairs_turn", vars: { side: "right" } }), "The stairs are a little to your right. Turn slightly right.");
  assert.equal(stairText({ key: "stairs_down_seen", vars: { side: "centre" } }, "es"), "Cuidado. Escaleras que bajan, delante. Camine despacio.");
});
