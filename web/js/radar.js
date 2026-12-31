// Live hazard radar: a large, high-contrast picture of what WayFarer sees, for low-vision users,
// sighted helpers and demos. The person is at the bottom centre; "ahead" is up; things to the
// left/right are drawn at their angle, nearer things lower. Purely visual: the canvas is
// aria-hidden, everything important is also spoken and shown as text.
import { RELEVANT, MOVERS } from "./hazards.js";

export const HFOV_DEG = 80;            // drawn spread of the camera view (a phone main camera sees about 65-70 degrees)

// Detection -> radar position. angle in degrees (negative = left), r in 0..1 (0 = at the person).
export function placeDet(det, w, h) {
  const cx = (det.box[0] + det.box[2]) / 2 / w;
  const hf = (det.box[3] - det.box[1]) / h;
  const near = Math.min(1, Math.max(0, (hf - 0.08) / 0.6));      // tall box = close
  return { angle: (cx - 0.5) * HFOV_DEG, r: 0.18 + 0.72 * (1 - near) };
}
export function sideAngle(side) { return side === "left" ? -26 : side === "right" ? 26 : 0; }

const KIND_SHAPE = (cls) => (cls === "person" ? "person" : MOVERS.has(cls) ? "vehicle" : cls === "head" ? "head"
  : cls.startsWith("stairs") ? "stairs" : cls === "drop" ? "drop" : "block");

// state: {mode, accent, dets, w, h, events:[{kind, side, urgency, label, t}], labels, find:{bearing, name}, stairs:{dir, side}, lost, now}
export function drawRadar(ctx, W, H, st, theme, reduceMotion = false) {
  // The fan is 2R*sin(50deg) wide and R tall: make it as big as the area allows.
  const cy = H * 0.92, R = Math.min(W / (2 * Math.sin(HFOV_DEG / 2 * Math.PI / 180)) * 0.96, cy - H * 0.1), cx = W / 2;
  const toXY = (angle, r) => { const a = (angle - 90) * Math.PI / 180; return [cx + Math.cos(a) * R * r, cy + Math.sin(a) * R * r]; };
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = theme.bg; ctx.fillRect(0, 0, W, H);

  // field of view and the walking path
  ctx.save();
  ctx.beginPath(); ctx.moveTo(cx, cy); ctx.arc(cx, cy, R, (-90 - HFOV_DEG / 2) * Math.PI / 180, (-90 + HFOV_DEG / 2) * Math.PI / 180); ctx.closePath();
  ctx.fillStyle = theme.field; ctx.fill();
  ctx.beginPath(); ctx.moveTo(cx, cy); ctx.arc(cx, cy, R, (-90 - 14) * Math.PI / 180, (-90 + 14) * Math.PI / 180); ctx.closePath();
  ctx.fillStyle = theme.path; ctx.fill();
  ctx.strokeStyle = theme.grid; ctx.lineWidth = Math.max(1, W / 400);
  for (const rr of [0.33, 0.66, 1]) { ctx.beginPath(); ctx.arc(cx, cy, R * rr, (-90 - HFOV_DEG / 2) * Math.PI / 180, (-90 + HFOV_DEG / 2) * Math.PI / 180); ctx.stroke(); }
  ctx.restore();

  const fs = Math.round(Math.max(14, W / 24) * (theme.scale || 1));
  const label = (text, x, y, color) => {
    ctx.font = `700 ${fs}px system-ui, sans-serif`; ctx.textAlign = "center"; ctx.textBaseline = "top";
    ctx.lineWidth = fs / 4; ctx.strokeStyle = theme.bg; ctx.strokeText(text, x, y); ctx.fillStyle = color; ctx.fillText(text, x, y);
  };
  const pulse = reduceMotion ? 0.5 : (Math.sin((st.now || 0) / 120) + 1) / 2;
  const S = Math.max(18, W / 16);

  function glyph(shape, x, y, color, size = S) {
    ctx.fillStyle = color; ctx.strokeStyle = theme.bg; ctx.lineWidth = size / 8;
    ctx.beginPath();
    if (shape === "person") { ctx.arc(x, y - size * 0.55, size * 0.28, 0, 7); ctx.moveTo(x - size * 0.42, y + size * 0.5); ctx.roundRect(x - size * 0.4, y - size * 0.2, size * 0.8, size * 0.75, size * 0.3); }
    else if (shape === "vehicle") ctx.roundRect(x - size * 0.7, y - size * 0.4, size * 1.4, size * 0.8, size * 0.25);
    else if (shape === "head") { ctx.moveTo(x, y + size * 0.55); ctx.lineTo(x - size * 0.65, y - size * 0.5); ctx.lineTo(x + size * 0.65, y - size * 0.5); ctx.closePath(); }
    else if (shape === "stairs") { const s = size * 0.36; ctx.moveTo(x - 2 * s, y + s * 1.2); for (let i = 0; i < 4; i++) { ctx.lineTo(x - 2 * s + i * s, y + s * 1.2 - i * s * 0.8 - s * 0.8); ctx.lineTo(x - 2 * s + (i + 1) * s, y + s * 1.2 - i * s * 0.8 - s * 0.8); } ctx.lineTo(x + 2 * s, y + s * 1.2); ctx.closePath(); }
    else if (shape === "drop") { ctx.rect(x - size, y - size * 0.18, size * 2, size * 0.36); }
    else ctx.roundRect(x - size * 0.5, y - size * 0.5, size, size, size * 0.15);
    ctx.fill(); ctx.stroke();
  }

  // detections; a fresh warning about the same thing is drawn on it (red, pulsing) instead of twice
  // newest warning per thing-and-side only (one person warned twice is still one person)
  const latest = new Map();
  for (const e of st.events || []) if ((st.now - e.t) / 1000 <= 2.5) latest.set(`${e.kind}:${e.side}`, e);
  const fresh = [...latest.values()];
  const used = new Set();
  const dets = (st.dets || []).filter((d) => RELEVANT.has(d.cls)).map((d) => {
    const p = placeDet(d, st.w, st.h), side = p.angle < -HFOV_DEG / 6 ? "left" : p.angle > HFOV_DEG / 6 ? "right" : "centre";
    const ei = fresh.findIndex((e, i) => !used.has(i) && e.side === side && (e.kind === d.cls || e.kind === "head"));
    if (ei >= 0) used.add(ei);
    return { d, p, ev: ei >= 0 ? fresh[ei] : null };
  });
  function warnAt(e, x, y) {
    const age = (st.now - e.t) / 1000, ring = S * (1.1 + 0.5 * pulse);
    ctx.beginPath(); ctx.arc(x, y, ring, 0, 7); ctx.lineWidth = S / 5; ctx.strokeStyle = theme.alert; ctx.globalAlpha = 1 - age / 2.5; ctx.stroke(); ctx.globalAlpha = 1;
    glyph(KIND_SHAPE(e.kind === "head" ? "head" : e.kind), x, y, theme.alert, S * 1.15);
    label(e.label, Math.max(W * 0.25, Math.min(W * 0.75, x)), y + S * 0.95, theme.alert);
  }
  for (const { d, p, ev } of dets) {
    const [x, y] = toXY(p.angle, p.r);
    if (ev) { warnAt(ev, x, y); continue; }
    glyph(KIND_SHAPE(d.cls), x, y, theme.thing);
    label(st.labels(d.cls), x, y + S * 0.65, theme.text);
  }
  fresh.forEach((e, i) => {
    if (used.has(i)) return;
    const [x, y] = toXY(sideAngle(e.side), e.kind === "head" ? 0.62 : e.approaching ? 0.5 : 0.38);
    warnAt(e, x, y);
  });
  // stairs / drop-off
  if (st.stairs) {
    const [x, y] = toXY(sideAngle(st.stairs.side), 0.55);
    glyph(st.stairs.dir === "drop" ? "drop" : "stairs", x, y, theme.warn, S * 1.3);
    label(st.stairs.label, x, y + S, theme.warn);
  }
  // find: big arrow towards the target
  if (st.find) {
    const ang = Math.max(-HFOV_DEG / 2, Math.min(HFOV_DEG / 2, (st.find.bearing ?? 0) * HFOV_DEG / 2));
    const [x1, y1] = toXY(ang, 0.25), [x2, y2] = toXY(ang, st.find.bearing == null ? 0.25 : 0.8);
    if (st.find.bearing != null) {
      ctx.strokeStyle = theme.find; ctx.lineWidth = S / 2.5; ctx.lineCap = "round";
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
      const a = Math.atan2(y2 - y1, x2 - x1), hs = S * 0.9;
      ctx.beginPath(); ctx.moveTo(x2 + Math.cos(a) * hs * 0.6, y2 + Math.sin(a) * hs * 0.6);
      ctx.lineTo(x2 + Math.cos(a + 2.5) * hs, y2 + Math.sin(a + 2.5) * hs); ctx.lineTo(x2 + Math.cos(a - 2.5) * hs, y2 + Math.sin(a - 2.5) * hs);
      ctx.closePath(); ctx.fillStyle = theme.find; ctx.fill();
    }
    label(st.find.name, cx, H * 0.12, theme.find);
  }
  // the person
  ctx.beginPath(); ctx.arc(cx, cy, S * 0.45, 0, 7); ctx.fillStyle = st.accent || theme.accent; ctx.fill();
  if (st.lost) {
    ctx.fillStyle = "rgba(160,0,0,0.78)"; ctx.fillRect(0, 0, W, H);
    ctx.font = `800 ${fs * 2}px system-ui, sans-serif`; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillStyle = "#fff";
    ctx.fillText(st.lostText || "GUIDE LOST", cx, H / 2);
  }
}
