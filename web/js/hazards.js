// Fast-loop hazard logic, ported from server/fast_loop.py. Pure functions, no DOM, no models.
//
// How "near" works without metric depth: Depth Anything gives relative inverse depth
// (bigger = closer) with an unknown scale. A chest-mounted camera always sees the floor
// about 1-1.5 m ahead in the bottom rows, so that floor patch is a per-frame reference.
// Anything in the walking corridor at least DEPTH_NEAR_RATIO x the floor reference is
// about as close as that floor. Scale-free, no calibration.
import { CFG } from "./config.js";

export const PEOPLE = new Set(["person"]);
export const VEHICLES = new Set(["car", "bus", "truck", "motorcycle", "bicycle", "train"]);
export const ANIMALS = new Set(["dog", "horse", "cow", "cat"]);
export const MOVERS = new Set([...PEOPLE, ...VEHICLES, ...ANIMALS]);
export const OBSTACLES = new Set(["chair", "bench", "dining table", "potted plant", "fire hydrant", "suitcase",
  "couch", "bed", "toilet", "refrigerator", "parking meter", "stop sign", "backpack", "handbag", "umbrella",
  "tv", "bicycle", "motorcycle", "sink", "oven"]);
export const HANGING = new Set(["backpack", "handbag", "umbrella", "tv", "potted plant", "kite", "clock",
  "traffic light"]);
export const RELEVANT = new Set([...MOVERS, ...OBSTACLES, ...HANGING]);

// ---------------- geometry ----------------
export function sideOf(cx, w) {
  if (cx < w / 3) return "left";
  if (cx > (2 * w) / 3) return "right";
  return "centre";
}
export function corridorBounds(w, frac = CFG.CORRIDOR_FRAC) {
  const half = (w * frac) / 2;
  return [w / 2 - half, w / 2 + half];
}
export function corridorOverlap(box, w, frac = CFG.CORRIDOR_FRAC) {
  const [x0, x1] = corridorBounds(w, frac);
  const inter = Math.max(0, Math.min(box[2], x1) - Math.max(box[0], x0));
  return inter / Math.max(1e-6, x1 - x0);
}
export function inCorridor(box, w, frac = CFG.CORRIDOR_FRAC, minOverlap = 0.15) {
  return corridorOverlap(box, w, frac) >= minOverlap;
}
export function isHeadLevel(box, h, band = CFG.HEAD_BAND_FRAC) {
  return box[1] < band * h && box[3] < (band + 0.30) * h;
}
export function boxArea(b) { return Math.max(0, b[2] - b[0]) * Math.max(0, b[3] - b[1]); }
export function boxIou(a, b) {
  const ix = Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]));
  const iy = Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
  const inter = ix * iy;
  const ua = boxArea(a) + boxArea(b) - inter;
  return ua > 0 ? inter / ua : 0;
}

// ---------------- depth (disp = {data: Float32Array, w, h}) ----------------
function median(arr) {
  if (!arr.length) return 0;
  const s = Float32Array.from(arr).sort();
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
function patch(disp, x0, x1, y0, y1) {
  const out = [];
  x0 = Math.max(0, x0); y0 = Math.max(0, y0); x1 = Math.min(disp.w, x1); y1 = Math.min(disp.h, y1);
  for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) out.push(disp.data[y * disp.w + x]);
  return out;
}
export function floorReference(disp, corridorFrac = CFG.CORRIDOR_FRAC, floorFrac = CFG.FLOOR_BAND_FRAC) {
  const [x0, x1] = corridorBounds(disp.w, corridorFrac).map(Math.round);
  const y0 = Math.floor(disp.h * (1 - floorFrac));
  return median(patch(disp, x0, x1, y0, disp.h));
}

export function depthHazards(disp, o = {}) {
  const c = { corridorFrac: CFG.CORRIDOR_FRAC, headFrac: CFG.HEAD_BAND_FRAC, floorFrac: CFG.FLOOR_BAND_FRAC,
    nearRatio: CFG.DEPTH_NEAR_RATIO, midCover: CFG.DEPTH_MIN_COVER, headCover: CFG.HEAD_MIN_COVER, ...o };
  if (!disp || !disp.data || !disp.w || !disp.h || disp.data.length < disp.w * disp.h) return [];
  const ref = floorReference(disp, c.corridorFrac, c.floorFrac);
  if (!Number.isFinite(ref) || ref <= 1e-6) return [];
  const [x0, x1] = corridorBounds(disp.w, c.corridorFrac).map(Math.round);
  const share = (y0, y1) => {
    let n = 0, near = 0;
    for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) {
      n++; if (disp.data[y * disp.w + x] / ref >= c.nearRatio) near++;
    }
    return n ? near / n : 0;
  };
  const headEnd = Math.max(1, Math.floor(disp.h * c.headFrac));
  const midStart = Math.floor(disp.h * c.headFrac);
  // The mid band stops well above the floor band, so the floor itself never triggers.
  const midEnd = Math.max(midStart + 1, Math.floor(disp.h * (1 - c.floorFrac - 0.13)));
  const hc = share(0, headEnd), mc = share(midStart, midEnd);
  const out = [];
  if (hc >= c.headCover) out.push({ kind: "head", side: "centre", cover: hc, key: "depth_head", urgency: 3, approaching: false });
  if (mc >= c.midCover) out.push({ kind: "obstacle", side: "centre", cover: mc, key: "depth_mid", urgency: 2, approaching: false });
  return out;
}

export function boxCloseness(disp, box, frameW, frameH, ref = null) {
  if (!disp) return null;
  const sx = disp.w / frameW, sy = disp.h / frameH;
  const [x1, y1, x2, y2] = box;
  const cx0 = x1 + (x2 - x1) * 0.25, cx1 = x2 - (x2 - x1) * 0.25;
  const cy0 = y1 + (y2 - y1) * 0.25, cy1 = y2 - (y2 - y1) * 0.25;
  const a = Math.floor(cx0 * sx), b = Math.max(a + 1, Math.floor(cx1 * sx));
  const c = Math.floor(cy0 * sy), d = Math.max(c + 1, Math.floor(cy1 * sy));
  const p = patch(disp, a, b, c, d);
  if (!p.length) return null;
  ref = ref == null ? floorReference(disp) : ref;
  if (ref <= 1e-6) return null;
  return median(p) / ref;
}

// ---------------- tracker: greedy IoU matching + box growth ----------------
export class Track {
  constructor(id, cls, box, t) { this.id = id; this.cls = cls; this.box = box; this.lastT = t; this.hist = []; }
  push(t, box) {
    this.hist.push([t, boxArea(box), (box[0] + box[2]) / 2]);
    if (this.hist.length > 20) this.hist.shift();
  }
  growthRate(window = 1.0) {
    if (this.hist.length < 3) return 0;
    const [tNow, aNow] = this.hist[this.hist.length - 1];
    const old = this.hist.find(([t]) => tNow - t <= window);
    if (!old) return 0;
    const dt = tNow - old[0];
    if (dt < 0.3 || old[1] <= 0 || aNow <= 0) return 0;
    return Math.log(aNow / old[1]) / dt;
  }
  approaching(threshold = CFG.APPROACH_GROWTH) { return this.growthRate() >= threshold; }
}

export class IoUTracker {
  constructor(iouThresh = CFG.TRACK_IOU, maxAge = CFG.TRACK_MAX_AGE_S) {
    this.iouThresh = iouThresh; this.maxAge = maxAge; this.tracks = new Map(); this.next = 1;
  }
  update(dets, t) {
    const pairs = [];
    dets.forEach((d, i) => { for (const [tid, tr] of this.tracks) if (tr.cls === d.cls) pairs.push([boxIou(d.box, tr.box), i, tid]); });
    pairs.sort((a, b) => b[0] - a[0]);
    const usedD = new Set(), usedT = new Set(), out = new Map();
    for (const [iou, i, tid] of pairs) {
      if (iou < this.iouThresh || usedD.has(i) || usedT.has(tid)) continue;
      usedD.add(i); usedT.add(tid); out.set(i, this.tracks.get(tid));
    }
    dets.forEach((d, i) => {
      let tr = out.get(i);
      if (!tr) { tr = new Track(this.next++, d.cls, d.box, t); this.tracks.set(tr.id, tr); out.set(i, tr); }
      tr.box = d.box; tr.lastT = t; tr.push(t, d.box);
    });
    for (const [tid, tr] of [...this.tracks]) if (t - tr.lastT > this.maxAge) this.tracks.delete(tid);
    return dets.map((d, i) => [d, out.get(i)]);
  }
}

// ---------------- hazard decision ----------------
// Event: {kind, side, urgency 1-3, key (for cooldown), approaching}
export function hazardsFromFrame(matched, disp, w, h) {
  const events = [];
  const ref = disp ? floorReference(disp) : null;
  let corridorObstacle = false;
  for (const [det, tr] of matched) {
    const { cls, box } = det;
    if (!RELEVANT.has(cls)) continue;
    const side = sideOf((box[0] + box[2]) / 2, w);
    const corr = inCorridor(box, w);
    const nearCorr = corridorOverlap(box, w, 0.6) > 0.1;
    const height = (box[3] - box[1]) / h;
    const close = disp ? boxCloseness(disp, box, w, h, ref) : null;
    const near = height >= CFG.BOX_NEAR_HEIGHT || (close != null && close >= CFG.DEPTH_NEAR_RATIO);
    const approaching = MOVERS.has(cls) && tr.approaching();
    const key = `trk${tr.id}`;
    if (HANGING.has(cls) && corr && isHeadLevel(box, h)) {
      events.push({ kind: "head", label: cls, side, urgency: 3, key, approaching: false });
      corridorObstacle = true;
    } else if (VEHICLES.has(cls) && approaching) {
      events.push({ kind: cls, side, urgency: corr || near ? 3 : 2, key, approaching: true });
    } else if ((PEOPLE.has(cls) || ANIMALS.has(cls)) && approaching && nearCorr) {
      events.push({ kind: cls, side, urgency: near && corr ? 3 : 2, key, approaching: true });
    } else if (corr && near) {
      events.push({ kind: cls, side, urgency: PEOPLE.has(cls) ? 1 : 2, key, approaching: false });
      corridorObstacle = true;
    }
  }
  if (disp) {
    for (const ev of depthHazards(disp)) {
      if (ev.kind === "obstacle" && corridorObstacle) continue;          // already announced by name
      if (ev.kind === "head" && events.some((e) => e.kind === "head")) continue;
      events.push(ev);
    }
  }
  events.sort((a, b) => b.urgency - a.urgency);
  return events;
}

// What is in view, for "What's ahead?" (no language model needed).
export function summarise(dets, w, h) {
  return dets.filter((d) => RELEVANT.has(d.cls) || d.cls === "door")
    .map((d) => ({ cls: d.cls, side: sideOf((d.box[0] + d.box[2]) / 2, w), height: (d.box[3] - d.box[1]) / h }))
    .sort((a, b) => b.height - a.height);
}
