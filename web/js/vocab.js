// Open-vocabulary naming: things the COCO detector has no class for (dustbin, pole, gutter,
// stairs...). A small CLIP-style model (MobileCLIP-S0) turns an image crop into a vector; the
// text prompts below are turned into vectors once, at build time (scripts/build_vocab.mjs),
// and saved to models/vocab_embeds.json, so the phone never needs the text model.
// Pure logic here: prompt list + classification from vectors (unit-tested).

// key -> { prompts, kind }  kind: "obstacle" | "structure" | "stairs" | "drop" | "background"
export const VOCAB = {
  dustbin:      { kind: "obstacle",  prompts: ["a dustbin", "a trash can", "a waste bin", "a rubbish bin"] },
  pole:         { kind: "obstacle",  prompts: ["a pole", "an electric pole", "a lamp post", "a metal post"] },
  pillar:       { kind: "obstacle",  prompts: ["a pillar", "a concrete column"] },
  tree:         { kind: "obstacle",  prompts: ["a tree trunk", "a tree"] },
  wall:         { kind: "structure", prompts: ["a wall", "a plain wall close up"] },
  door:         { kind: "structure", prompts: ["a door", "a closed door", "a wooden door"] },
  glass_door:   { kind: "structure", prompts: ["a glass door", "a glass wall"] },
  exit_sign:    { kind: "structure", prompts: ["a green exit sign", "an emergency exit sign", "an exit sign above a door"] },
  lift:         { kind: "structure", prompts: ["elevator doors", "a lift"] },
  fence:        { kind: "obstacle",  prompts: ["a fence", "a metal railing", "a gate"] },
  barrier:      { kind: "obstacle",  prompts: ["a road barrier", "a traffic cone", "a barricade"] },
  boxes:        { kind: "obstacle",  prompts: ["cardboard boxes", "a pile of boxes"] },
  bucket:       { kind: "obstacle",  prompts: ["a bucket", "a plastic container"] },
  generator:    { kind: "obstacle",  prompts: ["a power generator", "a petrol generator"] },
  stall:        { kind: "obstacle",  prompts: ["a street vendor stall", "a roadside kiosk", "a market stand"] },
  bush:         { kind: "obstacle",  prompts: ["a bush", "a hedge", "plants"] },
  signboard:    { kind: "obstacle",  prompts: ["a signboard", "a sign on a stand"] },
  table:        { kind: "obstacle",  prompts: ["a table", "a desk"] },
  stairs_up:    { kind: "stairs",    prompts: ["stairs going up", "a staircase going up", "steps leading up"] },
  stairs_down:  { kind: "stairs",    prompts: ["stairs going down", "a staircase going down", "steps leading down"] },
  escalator:    { kind: "stairs",    prompts: ["an escalator"] },
  ramp:         { kind: "structure", prompts: ["a ramp", "a sloped walkway"] },
  gutter:       { kind: "drop",      prompts: ["an open gutter", "an open drainage channel", "an open drain beside the road"] },
  pothole:      { kind: "drop",      prompts: ["a pothole", "a hole in the ground"] },
  kerb:         { kind: "drop",      prompts: ["a curb", "a raised kerb at the edge of the road"] },
  puddle:       { kind: "obstacle",  prompts: ["a puddle of water", "a flooded path"] },
  floor:        { kind: "background", prompts: ["an empty corridor", "an empty floor", "a clear walkway", "an empty road", "an open path"] },
  ceiling:      { kind: "background", prompts: ["a ceiling", "the sky", "an empty view"] },
};

export const TEMPLATE = (p) => `a photo of ${p}`;

// Flattened prompt list in a fixed order: [{key, text}]
export function promptList() {
  const out = [];
  for (const [key, v] of Object.entries(VOCAB)) for (const p of v.prompts) out.push({ key, text: TEMPLATE(p) });
  return out;
}

export function normalise(v) {
  let n = 0; for (let i = 0; i < v.length; i++) n += v[i] * v[i];
  n = Math.sqrt(n) || 1;
  const out = new Float32Array(v.length); for (let i = 0; i < v.length; i++) out[i] = v[i] / n;
  return out;
}

// vocab: {dim, keys: [key per prompt], data: flat Float32Array (prompts x dim), normalised}
// Returns [{key, p}] sorted by probability (softmax over labels; each label = its best prompt).
export function classify(imageEmb, vocab, scale = 100) {
  const img = normalise(imageEmb);
  const best = new Map();
  for (let i = 0; i < vocab.keys.length; i++) {
    let s = 0; const off = i * vocab.dim;
    for (let j = 0; j < vocab.dim; j++) s += img[j] * vocab.data[off + j];
    const k = vocab.keys[i];
    if (!best.has(k) || s > best.get(k)) best.set(k, s);
  }
  const entries = [...best.entries()];
  const mx = Math.max(...entries.map(([, s]) => s));
  const ex = entries.map(([k, s]) => [k, Math.exp(scale * (s - mx))]);
  const sum = ex.reduce((a, [, e]) => a + e, 0);
  return ex.map(([key, e]) => ({ key, p: e / sum })).sort((a, b) => b.p - a.p);
}

// A confident, non-background name, or null. Needs a clear winner (prob and margin).
export function confidentName(ranked, minP = 0.40, minMargin = 0.15) {
  if (!ranked || !ranked.length) return null;
  const [top, second] = ranked;
  if (VOCAB[top.key]?.kind === "background") return null;
  if (top.p < minP || (second && top.p - second.p < minMargin)) return null;
  return top.key;
}

export function kindOf(key) { return VOCAB[key]?.kind || null; }

// Image crops (fractions of the frame) the worker classifies.
export const CROPS = {
  centre: [1 / 3, 0.15, 2 / 3, 0.85],   // the walking path: names depth "obstacle" alerts
  head:   [0.30, 0.00, 0.70, 0.35],     // head band: names "head-level obstacle" alerts
  floor:  [0.15, 0.40, 0.85, 1.00],     // ground ahead: stairs, gutters, kerbs
  left:   [0.00, 0.15, 0.40, 0.90],
  right:  [0.60, 0.15, 1.00, 0.90],
};
