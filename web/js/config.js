// WayFarer AI (phone-only) configuration.
// Every value can be overridden from the page address for field tuning, e.g.
//   index.html?HEAD_MIN_COVER=0.25&ALERT_COOLDOWN_S=6
// Values mirror server/config.py so the two versions behave the same.

export const DEFAULTS = {
  // Detector (MediaPipe EfficientDet-Lite0, COCO classes)
  DET_SCORE: 0.35,
  DET_MAX_RESULTS: 12,

  // Walking corridor and bands (fractions of the frame)
  CORRIDOR_FRAC: 1 / 3,     // centre third = the walking path
  HEAD_BAND_FRAC: 0.30,     // top 30% = head level for a chest-mounted phone
  FLOOR_BAND_FRAC: 0.12,    // bottom rows = floor about 1-1.5 m ahead

  // Depth (relative inverse depth, bigger = closer). "Near" = as close as the floor reference.
  DEPTH_ENABLED: true,
  DEPTH_NEAR_RATIO: 0.90,
  DEPTH_MIN_COVER: 0.15,
  HEAD_MIN_COVER: 0.08,
  DEPTH_MAX_AGE_MS: 900,    // ignore a depth map older than this
  DEPTH_INPUT_W: 252,       // multiple of 14 (ViT patch size)
  DEPTH_INPUT_H: 196,
  VISION_INPUT_W: 512,      // frame size sent to the vision worker (depth resizes it again)
  VISION_INPUT_H: 384,
  NAMES_EVERY_MS: 600,      // run the naming model at most this often
  NAMES_MAX_AGE_MS: 1200,   // use a name for an alert only if it is this fresh

  BOX_NEAR_HEIGHT: 0.55,    // a box this tall is near even without depth
  APPROACH_GROWTH: 0.30,    // log box-area growth per second
  TRACK_IOU: 0.3,
  TRACK_MAX_AGE_S: 1.0,

  // Reading signs and room numbers (PP-OCRv4 mobile)
  OCR_EVERY_MS: 900,        // at most this often while navigating (slower when the phone is moving)
  OCR_MAX_SIDE: 736,        // text detector input size (long side); the reader uses full resolution crops
  OCR_MIN_CONF: 0.5,

  // Alert player
  ALERT_COOLDOWN_S: 3.0,
  STATIONARY_AFTER_S: 4.0,
  ALIVE_TICK_S: 5.0,        // soft tick when nothing has been said for this long (never silent > 5 s)
  LOST_AFTER_MS: 1500,      // no processed frame for this long = "Guide lost, please stop"
};

function parseValue(raw, def) {
  if (typeof def === "boolean") return ["1", "true", "yes", "on"].includes(String(raw).toLowerCase());
  const n = Number(raw);
  return Number.isFinite(n) ? n : def;
}

export function makeConfig(search = (typeof location !== "undefined" ? location.search : "")) {
  const cfg = { ...DEFAULTS };
  const params = new URLSearchParams(search || "");
  for (const [k, v] of params) if (k in DEFAULTS) cfg[k] = parseValue(v, DEFAULTS[k]);
  return cfg;
}

export const CFG = makeConfig();
