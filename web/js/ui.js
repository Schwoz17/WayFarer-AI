// Screen: live radar, colour-coded mode banner, alert flash, first-run onboarding, settings sheet.
// Everything here is visual or optional. Blind users keep the same two big buttons, full
// screen-reader labels and speech; nothing on the safety path waits for the UI.
import { drawRadar } from "./radar.js";
import { t, LABELS, LANGS } from "./phrases.js";
import { PRIO } from "./alerts.js";
import { loadSettings, saveSettings, applySettings, RATES } from "./settings.js";
import { classifyPose } from "./posture.js";

const THEME_COLOURS = {
  yellow: { bg: "#000", field: "#14140a", path: "#2a2600", grid: "#4a4420", thing: "#ffd400", text: "#fff", alert: "#ff4d4d", warn: "#ff9f1a", find: "#3ddc84", accent: "#ffd400" },
  white: { bg: "#000", field: "#121212", path: "#262626", grid: "#4a4a4a", thing: "#fff", text: "#fff", alert: "#ff5c5c", warn: "#ffb020", find: "#4be38f", accent: "#fff" },
  light: { bg: "#fff", field: "#f1f1f1", path: "#e2e2e2", grid: "#bdbdbd", thing: "#111", text: "#000", alert: "#c40000", warn: "#a35a00", find: "#00752f", accent: "#111" },
};
const MODE_ACCENT = { watching: null, navigating: "#33c6ff", finding: "#3ddc84", stairs: "#ff9f1a", lost: "#ff4d4d", loading: "#888" };

export function initUI({ $, player, L, getState, onLanguage, onReplay }) {
  const settings = loadSettings();
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  applySettings(settings, { player });

  /* ---------------- radar ---------------- */
  const canvas = $("radar"), ctx = canvas.getContext("2d");
  let lastDraw = 0;
  function frame(ts) {
    requestAnimationFrame(frame);
    if (ts - lastDraw < 66 || document.hidden || !$("main").offsetParent) return;      // ~15 fps
    lastDraw = ts;
    const r = canvas.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
    const W = Math.round(r.width * dpr), H = Math.round(r.height * dpr);
    if (!W || !H) return;
    if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H; }
    const st = getState();
    const theme = { ...(THEME_COLOURS[settings.theme] || THEME_COLOURS.yellow), scale: parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--text-scale")) || 1 };
    const lang = L();
    drawRadar(ctx, W, H, { ...st, now: performance.now(), accent: MODE_ACCENT[st.mode] || theme.accent,
      labels: (cls) => (LABELS[lang]?.[cls] || LABELS.en[cls] || cls), lostText: t("mode_lost", lang).toUpperCase() }, theme, reduceMotion);
    updateBanner(st);
  }
  requestAnimationFrame(frame);

  /* ---------------- mode banner + alert flash ---------------- */
  let lastBanner = "";
  function updateBanner(st) {
    const lang = L();
    const text = st.mode === "navigating" ? (st.navRoom ? t("mode_navigating", lang, { room: st.navRoom }) : t("mode_place", lang, { place: st.navPlace || "" }))
      : st.mode === "finding" ? t("mode_finding", lang, { target: st.findName || "" })
      : st.mode === "loading" && st.label ? st.label
      : st.mode === "watching" && settings.verbosity === "quiet" ? t("mode_quiet", lang)
      : t(`mode_${st.mode}`, lang);
    const key = st.mode + text + (st.navSeen || []).join(",");
    if (key === lastBanner) return;
    lastBanner = key;
    document.body.dataset.mode = st.mode;
    $("status").textContent = text;
    const strip = $("navStrip");
    if (st.mode === "navigating" && st.navRoom) {
      strip.hidden = false;
      strip.innerHTML = "";
      const goalN = String(st.navRoom).replace(/\D/g, "");
      const seen = (st.navSeen || []).map(String);
      for (const n of seen.filter((n) => n !== goalN).slice(-4)) { const c = document.createElement("span"); c.className = "chip"; c.textContent = n; strip.appendChild(c); }
      const goal = document.createElement("span"); goal.className = "chip goal" + (seen.includes(goalN) ? " seen" : "");
      goal.textContent = (seen.includes(goalN) ? "✓ " : "→ ") + st.navRoom; strip.appendChild(goal);
    } else strip.hidden = true;
  }
  function flash() {
    if (reduceMotion) return;
    document.body.classList.remove("flash"); void document.body.offsetWidth; document.body.classList.add("flash");
  }

  /* ---------------- settings sheet ---------------- */
  const sheet = $("settings");
  $("gear").addEventListener("click", () => { sheet.hidden = false; $("closeSettings").focus(); });
  $("closeSettings").addEventListener("click", () => { sheet.hidden = true; $("gear").focus(); });
  function bindChoice(name, key, parse = (v) => v) {
    for (const el of sheet.querySelectorAll(`[data-set="${name}"]`)) {
      el.setAttribute("aria-pressed", String(String(settings[key]) === el.dataset.value));
      el.addEventListener("click", () => {
        settings[key] = parse(el.dataset.value); saveSettings(settings); applySettings(settings, { player });
        for (const o of sheet.querySelectorAll(`[data-set="${name}"]`)) o.setAttribute("aria-pressed", String(o === el));
      });
    }
  }
  bindChoice("textSize", "textSize"); bindChoice("theme", "theme");
  bindChoice("speechRate", "speechRate", Number); bindChoice("verbosity", "verbosity");
  const vib = $("vibrationOnly"); vib.checked = settings.vibrationOnly;
  vib.addEventListener("change", () => { settings.vibrationOnly = vib.checked; saveSettings(settings); applySettings(settings, { player }); });
  const tones = $("tonesOn"); tones.checked = settings.tones;
  tones.addEventListener("change", () => { settings.tones = tones.checked; saveSettings(settings); applySettings(settings, { player }); });
  $("replayTour").addEventListener("click", () => { sheet.hidden = true; startOnboarding(); });

  /* ---------------- first-run onboarding ---------------- */
  const ob = $("onboard");
  const steps = ["ob_lang", "ob_mount", "ob_sound", "ob_tour"];
  let step = 0, poseTimer = null;
  function speak(key, prio = PRIO.guide) { const s = t(key, L()); $("obText").textContent = s; player.say(s, prio, { keep: true }); }
  function show(i) {
    step = i; clearInterval(poseTimer);
    for (const el of ob.querySelectorAll("[data-step]")) el.hidden = el.dataset.step !== steps[i];
    $("obCount").textContent = `${i + 1} / ${steps.length}`;
    speak(steps[i]);
    if (steps[i] === "ob_mount") watchMount();
    $("obNext").textContent = i === steps.length - 1 ? "Done" : "Next";
    $("obNext").focus();
  }
  function watchMount() {
    let okSince = null, lastSaid = performance.now(), seen = false;
    const status = $("obPose");
    poseTimer = setInterval(() => {
      const b = window.__wfPose?.beta, g = window.__wfPose?.gamma;
      if (b == null) { if (!seen && performance.now() - lastSaid > 3500) { seen = true; status.textContent = "—"; speak("ob_mount_none"); } return; }
      seen = true;
      const p = classifyPose(b, g);
      status.textContent = p === "ok" ? "✓" : p === "down" ? "↓" : p === "up" ? "↑" : "↔";
      status.className = "pose " + p;
      if (p === "ok") { okSince ??= performance.now(); if (performance.now() - okSince > 2000) { clearInterval(poseTimer); speak("ob_mount_ok"); } }
      else { okSince = null; if (performance.now() - lastSaid > 4500) { lastSaid = performance.now(); player.say(t(`pose_${p}`, L()), PRIO.guide); } }
    }, 250);
  }
  function startOnboarding() { ob.hidden = false; player.say(t("ob_welcome", L()), PRIO.guide, { keep: true }); show(0); }
  function finish() {
    clearInterval(poseTimer); ob.hidden = true; settings.onboarded = true; saveSettings(settings);
    player.say(t("ob_done", L()), PRIO.guide); $("ahead").focus();
  }
  $("obNext").addEventListener("click", () => (step >= steps.length - 1 ? finish() : show(step + 1)));
  $("obSkip").addEventListener("click", finish);
  $("obTest").addEventListener("click", async () => {
    player.tone("left", 2); player.say(t("ob_left", L()), PRIO.answer);
    setTimeout(() => { player.tone("right", 2); player.say(t("ob_right", L()), PRIO.answer); }, 1300);
    setTimeout(() => { try { navigator.vibrate([250, 100, 250]); } catch (_) {} }, 2600);
  });
  const langGrid = $("obLangs");
  for (const [code, name] of Object.entries(LANGS)) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = name; b.lang = code;
    b.addEventListener("click", async () => { await onLanguage(code); show(1); });
    langGrid.appendChild(b);
  }
  window.addEventListener("deviceorientation", (e) => { window.__wfPose = { beta: e.beta, gamma: e.gamma }; });

  return {
    settings, flash,
    maybeOnboard() { if (!settings.onboarded) startOnboarding(); },
    quiet: () => settings.verbosity === "quiet",
  };
}
