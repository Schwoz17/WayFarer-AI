// Sign and room-number understanding, ported from server/slow_loop.py. Pure logic.
// OCR items [{text, box: [x1,y1,x2,y2], conf}] -> observation
//   {signs: [{text, arrow, side, rooms, floor, place, meaning, approx_m}], doors: [{label, side, approx_m}],
//    stairs: {seen, side, direction}, lift: {seen, side}, exits: [...]}

// On wayfinding signs an up arrow means "straight ahead", not "upstairs".
const ARROWS = { "←": "left", "⬅": "left", "↰": "left", "→": "right", "➡": "right", "↱": "right",
  "↑": "ahead", "⬆": "ahead", "↖": "left", "↗": "right" };
const ARROW_GLYPHS = "←⬅↰→➡↱↑⬆↓⬇↖↗";
const ARROW_WORDS = [
  ["up", /\b(upstairs|up the stairs|go up|en haut|arriba|oben)\b/],
  ["down", /\b(downstairs|go down|en bas|abajo|unten|basement)\b/],
  ["left", /\b(left|à gauche|gauche|izquierda|links)\b/],
  ["right", /\b(right|à droite|droite|derecha|rechts)\b/],
  ["ahead", /\b(straight ahead|ahead|tout droit|todo recto|geradeaus)\b/],
];
const ROOM_PREFIX = "(?:rooms?|rm|salles?|bureaux?|offices?|labs?|sala|salas|raum|zimmer|aula|lt|lecture theatre|ofis|yara|ọ́fíìsì)";
const RANGE_RE = new RegExp(ROOM_PREFIX + "?\\s*([A-Z]?\\d{1,4})\\s*(?:-|–|—|to|à|au|bis|~|\\.\\.)\\s*([A-Z]?\\d{1,4})", "i");
const ROOM_RE = new RegExp("(?<![\\w])" + ROOM_PREFIX + "\\.?\\s*(?:no\\.?|n°|#)?\\s*([A-Z]{0,2}\\d{1,4}[A-Z]?)\\b", "gi");
const BARE_NUMBER_RE = /^\s*([A-Z]{0,2}\s?\d{2,4}[A-Z]?)\s*$/i;
const FLOOR_RE = /(?:floor|level|étage|niveau|piso|planta|stock)\s*(-?\d+)|(-?\d+)\s*(?:st|nd|rd|th|e|ème|er)?\s*(?:floor|étage|niveau|piso)/i;

const PLACE_WORDS = [
  ["exit", /\b(exit|way out|emergency exit|sortie|salida|ausgang|ìjáde|fita)\b/i],
  ["toilet", /\b(toilets?|restrooms?|wc|gents|ladies|washrooms?|toilettes|baños|aseos)\b/i],
  ["stairs", /\b(stairs|staircase|stairway|escalier|escalera|treppe)\b/i],
  ["lift", /\b(lift|elevator|ascenseur|ascensor|aufzug)\b/i],
  ["entrance", /\b(entrance|way in|entrée|entrada|eingang)\b/i],
  ["reception", /\b(reception|information|enquiries|accueil|recepción)\b/i],
];

export const normText = (s) => (s || "").normalize("NFC").replace(/\s+/g, " ").trim();
export function roomDigits(label) { const m = (label || "").match(/\d+/g); return m ? parseInt(m.join(""), 10) : null; }

export function parseRoomRange(text) {
  const m = normText(text).match(RANGE_RE);
  if (!m) return null;
  let lo = roomDigits(m[1]), hi = roomDigits(m[2]);
  if (lo == null || hi == null) return null;
  if (lo > hi) [lo, hi] = [hi, lo];
  if (hi - lo > 500) return null;              // probably opening hours, not rooms
  return [lo, hi];
}

export function parseRoomNumbers(text) {
  const t = normText(text);
  const noRange = t.replace(new RegExp(RANGE_RE.source, "gi"), "");
  ROOM_RE.lastIndex = 0;
  const found = [...noRange.matchAll(ROOM_RE)].map((m) => m[1].toUpperCase());
  if (!found.length && RANGE_RE.test(t)) return [];
  if (!found.length) { const m = t.match(BARE_NUMBER_RE); if (m) found.push(m[1].replace(/\s/g, "").toUpperCase()); }
  return [...new Set(found)];
}

export function parseFloorText(text) { const m = normText(text).match(FLOOR_RE); return m ? parseInt(m[1] ?? m[2], 10) : null; }

export function detectArrow(text) {
  for (const ch of text || "") if (ARROWS[ch]) return ARROWS[ch];
  const low = normText(text).toLowerCase();
  for (const [dir, re] of ARROW_WORDS) if (re.test(low)) return dir;
  return null;
}

export function placeFromText(text) { for (const [p, re] of PLACE_WORDS) if (re.test(text || "")) return p; return null; }
export const stripArrows = (t) => (t || "").replace(new RegExp(`\\s*[${ARROW_GLYPHS}]\\s*`, "g"), " ").trim();

export function sideFromX(cx, w) { return cx < w * 0.4 ? "left" : cx > w * 0.6 ? "right" : "centre"; }

// Rough distance from text height: phone camera vertical FOV ~50 deg, frame ~0.93 m tall at 1 m.
export function estimateDistanceM(boxHFrac, textHM = 0.075) {
  if (!(boxHFrac > 0)) return 10;
  return Math.round(Math.max(0.5, Math.min(15, textHM / (0.93 * boxHFrac))) * 10) / 10;
}

// Join OCR lines that belong to one sign (stacked, overlapping horizontally). Bare numbers never join.
export function groupLines(items) {
  const blocks = [];
  for (const it of [...items].sort((a, b) => a.box[1] - b.box[1] || a.box[0] - b.box[0])) {
    const text = normText(it.text);
    if (!text) continue;
    const [x1, y1, x2, y2] = it.box, lh = Math.max(1, y2 - y1);
    let target = null;
    if (!BARE_NUMBER_RE.test(text)) {
      for (const b of blocks) {
        if (BARE_NUMBER_RE.test(b.text)) continue;
        const [bx1, , bx2, by2] = b.box;
        const ov = Math.min(x2, bx2) - Math.max(x1, bx1);
        if (ov > 0.3 * Math.min(x2 - x1, bx2 - bx1) && y1 - by2 >= 0 && y1 - by2 < 0.8 * lh) { target = b; break; }
      }
    }
    if (target) {
      const [bx1, by1, bx2, by2] = target.box;
      target.text += " " + text;
      target.box = [Math.min(x1, bx1), by1, Math.max(x2, bx2), Math.max(y2, by2)];
      target.lineH = Math.max(target.lineH, lh); target.conf = Math.min(target.conf, it.conf ?? 1);
    } else blocks.push({ text, box: [x1, y1, x2, y2], conf: it.conf ?? 1, lineH: lh });
  }
  return blocks;
}

export function emptyObservation(t = 0) { return { t, signs: [], doors: [], stairs: { seen: false }, lift: { seen: false } }; }

export function observationFromOcr(items, w, h, { minConf = 0.5, t = 0 } = {}) {
  const obs = emptyObservation(t);
  for (const it of groupLines(items.filter((i) => (i.conf ?? 1) >= minConf))) {
    const text = it.text, [x1, , x2] = it.box;
    const side = sideFromX((x1 + x2) / 2, w), dist = estimateDistanceM(it.lineH / h);
    const rooms = parseRoomNumbers(text), rng = parseRoomRange(text);
    if (rooms.length && !rng && text.length <= 14) {
      for (const r of rooms) obs.doors.push({ label: r, side, approx_m: dist, conf: it.conf });
      continue;
    }
    const sign = { text, arrow: detectArrow(text), side, approx_m: dist, conf: it.conf };
    if (rng) sign.rooms = rng;
    const fl = parseFloorText(text); if (fl != null) sign.floor = fl;
    const place = placeFromText(stripArrows(text));
    if (place) {
      sign.place = place;
      if (place === "stairs") obs.stairs = { seen: true, side, approx_m: dist, direction: sign.arrow };
      if (place === "lift") obs.lift = { seen: true, side, approx_m: dist };
    }
    obs.signs.push(sign);
  }
  return obs;
}

// Multi-frame confirmation: OCR misreads (e.g. "204" as "284") rarely repeat. A door label counts
// once it is read in `need` of the last `window` OCR passes, or once at high confidence.
export class Confirmer {
  constructor(need = 2, window = 3, highConf = 0.93) { this.need = need; this.window = window; this.highConf = highConf; this.passes = []; }
  push(obs) {
    this.passes.push(new Set(obs.doors.map((d) => d.label)));
    if (this.passes.length > this.window) this.passes.shift();
    const doors = obs.doors.filter((d) => (d.conf ?? 0) >= this.highConf || this.passes.filter((p) => p.has(d.label)).length >= this.need);
    return { ...obs, doors, unconfirmed: obs.doors.filter((d) => !doors.includes(d)) };
  }
}
