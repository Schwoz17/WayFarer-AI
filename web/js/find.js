// "Find the door / exit / a chair": a beeping guide, like a metal detector. Pure logic.
// Evidence each update comes from three places:
//   - the detector (chair, person, bench, table...): exact boxes
//   - the naming model on 5 vertical strips (door, stairs, lift, exit sign, dustbin...): rough bearing
//   - OCR signs (EXIT, TOILETS...): side and rough distance
// Output: a beep pattern (faster and higher when the target is straight ahead, panned to its side)
// and short spoken lines. It never claims the target is there unless it was seen in 2 updates.

export const FIND = { LOST_S: 4, SEEN_HITS: 2, ARRIVE_H: 0.6, ARRIVE_M: 1.5, STRIP_MIN_P: 0.35 };

// Five overlapping vertical strips (fractions of the frame) for the naming model in find mode.
export const STRIPS = [[0.00, 0.30], [0.175, 0.475], [0.35, 0.65], [0.525, 0.825], [0.70, 1.00]];
export const STRIP_CENTRES = STRIPS.map(([a, b]) => (a + b) / 2);

// Which detector classes / naming keys / sign places count for each findable target.
export const TARGETS = {
  door: { names: ["door", "glass_door"], classes: [], places: [] },
  exit: { names: ["exit_sign"], classes: [], places: ["exit"] },
  chair: { names: [], classes: ["chair", "bench", "couch"], places: [] },
  bench: { names: [], classes: ["bench"], places: [] },
  table: { names: ["table"], classes: ["dining table"], places: [] },
  stairs: { names: ["stairs_up", "stairs_down"], classes: [], places: ["stairs"] },
  lift: { names: ["lift"], classes: [], places: ["lift"] },
  dustbin: { names: ["dustbin"], classes: [], places: [] },
  person: { names: [], classes: ["person"], places: [] },
};

// -> best candidate {bearing (-1 left .. +1 right), near (bool), source} or null
export function locate(target, { dets = [], w = 640, h = 480, strips = null, signs = [], closeAt = null } = {}) {
  const T = TARGETS[target]; if (!T) return null;
  const cands = [];
  for (const d of dets) if (T.classes.includes(d.cls)) {
    const cx = (d.box[0] + d.box[2]) / 2 / w, bh = (d.box[3] - d.box[1]) / h;
    cands.push({ bearing: cx * 2 - 1, near: bh >= FIND.ARRIVE_H, score: d.score ?? 0.6, source: "detector", height: bh });
  }
  if (strips && T.names.length) {
    // strips: [[{key,p}...] per strip]; weight strip centres by the target's probability
    const ps = strips.map((ranked) => Math.max(0, ...ranked.filter((r) => T.names.includes(r.key)).map((r) => r.p)));
    const best = Math.max(...ps);
    if (best >= FIND.STRIP_MIN_P) {
      let sw = 0, sx = 0; ps.forEach((p, i) => { if (p >= best * 0.6) { sw += p; sx += p * STRIP_CENTRES[i]; } });
      const bi = ps.indexOf(best);
      cands.push({ bearing: (sx / sw) * 2 - 1, near: closeAt ? closeAt(STRIPS[bi]) : false, score: best, source: "naming" });
    }
  }
  for (const s of signs) if (T.places.includes(s.place)) {
    const b = s.side === "left" ? -0.6 : s.side === "right" ? 0.6 : 0;
    cands.push({ bearing: b, near: (s.approx_m ?? 9) <= FIND.ARRIVE_M, score: 0.9, source: "sign", arrow: s.arrow, text: s.text });
  }
  if (!cands.length) return null;
  return cands.sort((a, b) => b.score - a.score)[0];
}

// Beep pattern from a bearing: aligned = fast and high; off to a side = slower, lower, panned.
export function beepFor(bearing) {
  const off = Math.min(1, Math.abs(bearing));
  return { intervalMs: Math.round(140 + 760 * off), freq: Math.round(1200 - 500 * off), pan: Math.max(-1, Math.min(1, bearing)) };
}

export class FindGuide {
  constructor(target) { this.target = target; this.hits = 0; this.lastSeen = -1e9; this.started = null; this.announced = false; this.done = false; this.lostSaid = -1e9; this.lastSide = null; }
  // c: locate() result or null. Returns {beep|null, say: [{key, vars, prio}], done}
  update(c, t) {
    const out = { beep: null, say: [], done: false };
    if (this.started == null) this.started = t;
    if (this.done) return { ...out, done: true };
    if (c) {
      this.hits++; this.lastSeen = t;
      if (this.hits >= FIND.SEEN_HITS) {
        const side = c.bearing < -0.25 ? "left" : c.bearing > 0.25 ? "right" : "centre";
        if (!this.announced) { this.announced = true; this.lastSide = side; out.say.push({ key: "find_seen", vars: { side }, prio: "guide" }); }
        else if (c.source === "sign" && c.arrow && side !== this.lastSide) { this.lastSide = side; out.say.push({ key: "find_sign", vars: { side, arrow: c.arrow, text: c.text }, prio: "guide" }); }
        if (c.near && Math.abs(c.bearing) <= 0.35) {
          this.done = true; out.say.push({ key: "find_arrived", vars: { side }, prio: "guide", arrive: true }); out.done = true; return out;
        }
        out.beep = beepFor(c.bearing);
      }
    } else {
      if (t - this.lastSeen > 1.0) this.hits = 0;
      const since = Math.min(t - this.lastSeen, t - this.started);
      if (since >= FIND.LOST_S && t - this.lostSaid >= 8) {
        this.lostSaid = t; out.say.push({ key: this.announced ? "find_lost" : "find_none", prio: "guide" });
      }
    }
    return out;
  }
}
