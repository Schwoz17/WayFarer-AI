// User settings, kept on this phone only (localStorage). No account, nothing sent anywhere.
export const DEFAULT_SETTINGS = {
  textSize: "L",          // S | M | L | XL
  theme: "yellow",        // yellow (yellow on black) | white (white on black) | light (black on white)
  speechRate: 1,          // 0.8 slower | 1 normal | 1.25 faster | 1.5 fastest
  verbosity: "normal",    // quiet: warnings and arrivals in words, "still guiding" as a soft tick | normal
  vibrationOnly: false,   // no speech or tones; warnings and guidance by vibration, text on screen
  tones: true,
  onboarded: false,
};
export const TEXT_SCALE = { S: 0.9, M: 1, L: 1.15, XL: 1.4 };
export const THEMES = ["yellow", "white", "light"];
export const RATES = [0.8, 1, 1.25, 1.5];

const KEY = "wf_settings";
export function loadSettings(storage = globalThis.localStorage) {
  try { return { ...DEFAULT_SETTINGS, ...JSON.parse(storage?.getItem(KEY) || "{}") }; } catch (_) { return { ...DEFAULT_SETTINGS }; }
}
export function saveSettings(s, storage = globalThis.localStorage) { try { storage?.setItem(KEY, JSON.stringify(s)); } catch (_) {} }

export function applySettings(s, { root = globalThis.document?.documentElement, player = null } = {}) {
  if (root) {
    root.dataset.theme = THEMES.includes(s.theme) ? s.theme : "yellow";
    root.style.setProperty("--text-scale", String(TEXT_SCALE[s.textSize] || 1));
  }
  if (player) {
    player.rateScale = RATES.includes(s.speechRate) ? s.speechRate : 1;
    player.vibrationOnly = !!s.vibrationOnly;
    player.muteTones = !s.tones || !!s.vibrationOnly;
  }
}
