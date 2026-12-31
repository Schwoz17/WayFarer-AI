// Stairs and drop-offs from the depth map, plus step-by-step stair guidance. Pure logic.
//
// Geometry: for a flat floor, inverse depth (disparity) of the ground is a straight line in
// image rows (pinhole camera), largest at the bottom. We fit that line on the bottom rows
// (the floor just ahead), extend it upwards, and compare:
//   - much FARTHER than the floor line, suddenly  -> drop-off ahead (stairs down, gutter, kerb)
//   - much CLOSER than the floor line, and still receding upwards -> rising ground (stairs up / ramp)
//     (a wall is closer too, but does not recede: it stays at one depth)
// The naming model (vocab.js) then says whether it is stairs, a gutter, a kerb... When the two
// disagree, WayFarer says it is not sure and asks the person to stop and check with the cane.
import { CFG } from "./config.js";

export const STAIRS = {
  FIT_FRAC: 0.15,      // bottom rows used to fit the floor line
  DROP_RATIO: 0.75,    // this much farther than the floor line = drop
  UP_RATIO: 1.15,      // this much closer = rising ground
  MIN_SPAN: 0.12,      // rising ground must cover this share of the rows
  NEAR_DOWN: 0.62,     // drop edge below this row (fraction from top) = right in front
  NEAR_UP: 0.55,
};

function median(a) { const s = Float32Array.from(a).sort(); const m = s.length >> 1; return s.length ? (s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2) : 0; }

export function rowProfile(disp, x0f, x1f) {
  const x0 = Math.max(0, Math.floor(disp.w * x0f)), x1 = Math.min(disp.w, Math.ceil(disp.w * x1f));
  const p = new Float32Array(disp.h), row = [];
  for (let y = 0; y < disp.h; y++) {
    row.length = 0;
    for (let x = x0; x < x1; x++) row.push(disp.data[y * disp.w + x]);
    p[y] = median(row);
  }
  const s = new Float32Array(disp.h);   // light smoothing
  for (let y = 0; y < disp.h; y++) s[y] = (p[Math.max(0, y - 1)] + p[y] + p[Math.min(disp.h - 1, y + 1)]) / 3;
  return s;
}

export function fitFloor(p, fitFrac = STAIRS.FIT_FRAC) {
  const h = p.length, y0 = Math.floor(h * (1 - fitFrac));
  let n = 0, sx = 0, sy = 0, sxx = 0, sxy = 0;
  for (let y = y0; y < h; y++) { n++; sx += y; sy += p[y]; sxx += y * y; sxy += y * p[y]; }
  const den = n * sxx - sx * sx;
  if (n < 3 || den === 0) return null;
  const a = (n * sxy - sx * sy) / den, b = (sy - a * sx) / n;
  if (!(a > 0)) return null;           // floor must get closer towards the bottom
  return { a, b, y0 };
}

// One column band. Returns {kind: "down"|"up"|null, row (fraction from top), texture}
export function analyseBand(p, o = STAIRS) {
  const fit = fitFloor(p, o.FIT_FRAC);
  if (!fit) return { kind: null };
  const h = p.length, pred = (y) => fit.a * y + fit.b;
  const bottom = pred(h - 1), minRow = Math.max(0, Math.ceil(-fit.b / fit.a));
  const valid = (y) => pred(y) > 0.2 * bottom;
  const run = Math.max(2, Math.round(0.04 * h));
  // Drop: scan up from the fitted floor; first sustained run of "much farther" rows.
  for (let y = fit.y0 - 1; y > minRow + run && valid(y); y--) {
    let ok = true;
    for (let k = 0; k < run; k++) if (!(p[y - k] / pred(y - k) < o.DROP_RATIO)) { ok = false; break; }
    if (ok) {
      const below = p[Math.min(h - 1, y + 2)] / pred(Math.min(h - 1, y + 2));
      if (below > 0.85) return { kind: "down", row: (y + 1) / h, texture: false };
    }
  }
  // Rising ground: a span of rows much closer than the floor line that still recedes upwards.
  let best = null, start = null;
  for (let y = fit.y0 - 1; y >= minRow && valid(y); y--) {
    const close = p[y] / pred(y) > o.UP_RATIO;
    if (close && start === null) start = y;
    if ((!close || y === minRow || !valid(y - 1)) && start !== null) {
      const end = close ? y : y + 1;
      if (!best || start - end > best.start - best.end) best = { start, end };
      start = null;
    }
  }
  if (best && (best.start - best.end) / h >= o.MIN_SPAN && p[best.end] < 0.9 * p[best.start]) {
    // Staircase texture: alternating flat (riser) and steep (tread) runs of the profile.
    const d = []; for (let y = best.end; y < best.start; y++) d.push(Math.abs(p[y + 1] - p[y]));
    const md = median(d) || 1e-6;
    let runs = 0, prev = null;
    for (const v of d) { const flat = v < 0.35 * md; if (flat !== prev) { runs++; prev = flat; } }
    return { kind: "up", row: best.start / h, texture: runs >= 4 };
  }
  return { kind: null };
}

// Left / centre / right bands; the strongest wins, centre preferred on ties.
export function stairsFromDepth(disp, o = STAIRS) {
  if (!disp || !disp.data || disp.h < 20) return null;
  const bands = { left: [0, 1 / 3], centre: [1 / 3, 2 / 3], right: [2 / 3, 1] };
  const res = {};
  for (const [side, [a, b]] of Object.entries(bands)) res[side] = analyseBand(rowProfile(disp, a, b), o);
  const pick = ["centre", "left", "right"].find((s) => res[s].kind === "down")
    || ["centre", "left", "right"].find((s) => res[s].kind === "up");
  if (!pick) return null;
  const r = res[pick];
  const near = r.kind === "down" ? r.row >= o.NEAR_DOWN : r.row >= o.NEAR_UP;
  return { kind: r.kind, side: pick, row: r.row, near, texture: r.texture };
}

// ---------------- guidance ----------------
// Input each update: {t (s), geo (stairsFromDepth or null), name ({key, p} best label of the
// floor crop, or null), steps (count or null)}. Output: [{key (phrase), vars, prio, urgency}]
const DIR = { stairs_up: "up", stairs_down: "down", escalator: "escalator" };
const DROPS = new Set(["gutter", "kerb", "pothole"]);

export class StairGuide {
  constructor() { this.reset(); this.cooldownUntil = 0; }
  reset() { this.state = "idle"; this.dir = null; this.side = "centre"; this.ev = []; this.lastSeen = 0; this.lastPrompt = 0; this.edgeT = 0; this.edgeSteps = null; this.dropSaid = -Infinity; }

  update({ t, geo = null, name = null, steps = null }) {
    const out = [];
    const nameDir = name && name.p >= 0.45 ? DIR[name.key] || null : null;
    const nameDrop = name && name.p >= 0.45 && DROPS.has(name.key) ? name.key : null;
    // Evidence for this update
    let e = null;
    if (geo && nameDir && nameDir !== "escalator" && geo.kind !== nameDir) e = "unsure";
    else if (geo && nameDir === geo.kind) e = geo.kind;
    else if (nameDir && name.p >= 0.6) e = nameDir;
    else if (geo && geo.kind === "up" && geo.texture) e = "up";
    if (e) { this.ev.push([t, e]); this.lastSeen = t; if (geo) this.side = geo.side; }
    this.ev = this.ev.filter(([tt]) => t - tt <= 1.5);

    const counts = {}; for (const [, x] of this.ev) counts[x] = (counts[x] || 0) + 1;
    const confirmed = ["down", "up", "escalator"].find((d) => (counts[d] || 0) >= 2);

    // A drop right in front is urgent even before it is known to be stairs (gutter, kerb, hole).
    // Once stairs going down are confirmed, the stair phrases take over (no double warning).
    if (geo && geo.kind === "down" && geo.near && this.state === "idle" && confirmed !== "down" && nameDir !== "down" && t - this.dropSaid > 4) {
      this.dropSaid = t;
      out.push({ key: nameDrop ? `drop_${nameDrop}` : "drop_ahead", prio: "alert", urgency: 3 });
      return out;
    }

    if (this.state === "idle") {
      if (t < this.cooldownUntil) return out;
      if ((counts.unsure || 0) >= 2) {
        this.state = "approach"; this.dir = null; this.lastPrompt = t;
        out.push({ key: "stairs_unsure", prio: "alert", urgency: 2 });
      } else if (confirmed && geo && geo.near) {        // first seen already at the edge
        this.state = "edge"; this.dir = confirmed; this.edgeT = t; this.edgeSteps = steps; this.lastPrompt = t;
        out.push({ key: `stairs_${confirmed}_edge`, prio: confirmed === "down" ? "alert" : "guide", urgency: 3 });
      } else if (confirmed) {
        this.state = "approach"; this.dir = confirmed; this.lastPrompt = t;
        out.push({ key: `stairs_${confirmed}_seen`, vars: { side: this.side }, prio: confirmed === "down" ? "alert" : "guide", urgency: confirmed === "down" ? 3 : 2 });
      }
      return out;
    }

    if (this.state === "approach") {
      if (t - this.lastSeen > 4) {
        out.push({ key: "stairs_lost", prio: "guide" }); this.reset(); return out;
      }
      if (geo && geo.near && (this.dir || geo.kind)) {
        this.dir = this.dir || geo.kind;
        this.state = "edge"; this.edgeT = t; this.edgeSteps = steps; this.lastPrompt = t;
        out.push({ key: `stairs_${this.dir}_edge`, prio: this.dir === "down" ? "alert" : "guide", urgency: 3 });
      } else if (this.side !== "centre" && t - this.lastPrompt >= 3) {
        this.lastPrompt = t;
        out.push({ key: "stairs_turn", vars: { side: this.side }, prio: "guide" });
      }
      return out;
    }

    if (this.state === "edge") {
      const moving = steps != null && this.edgeSteps != null ? steps - this.edgeSteps >= 2 : t - this.edgeT >= 5;
      if (moving) {
        this.state = "on"; this.lastPrompt = t;
        out.push({ key: `stairs_${this.dir}_on`, prio: "guide" });
      }
      return out;
    }

    if (this.state === "on") {
      const clear = t - this.lastSeen >= 2.5 && (!geo || geo.kind === null) && (!name || name.key === "floor" || !DIR[name.key]);
      if (clear) {
        out.push({ key: "stairs_end", prio: "guide" });
        this.reset(); this.cooldownUntil = t + 8;
      } else if (t - this.lastPrompt >= 5) {
        this.lastPrompt = t;
        out.push({ key: `stairs_${this.dir}_on`, prio: "guide" });
      }
    }
    return out;
  }
}
