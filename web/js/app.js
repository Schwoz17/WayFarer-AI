// WayFarer AI, phone-only. Everything runs on the phone: camera -> detector (+ depth in a
// worker) -> hazard logic -> alert player. No server, no internet after the first load.
// Safety path rules (from CLAUDE.md): the detector loop never waits on depth or anything slow;
// alerts interrupt speech; never silent > 5 s; "Guide lost, please stop" if the loop stalls.
import { CFG } from "./config.js";
import { IoUTracker, hazardsFromFrame, summarise } from "./hazards.js";
import { AlertPolicy, Stillness, PRIO, phrase } from "./alerts.js";
import { t, describe, LANGS, LABELS, PHRASES, stairText, OWN_VOICE_LANGS } from "./phrases.js";
import { OwnVoice } from "./voice.js";
import { MOVERS } from "./hazards.js";
import { Player } from "./player.js";
import { createDetector, createDemoDetector } from "./detector.js";
import { StairGuide, stairsFromDepth } from "./stairs.js";
import { CROPS, confidentName, kindOf } from "./vocab.js";
import { EvalLog } from "./evallog.js";
import { initGuide } from "./guide.js";
import { initUI } from "./ui.js";
import { findTargetName } from "./phrases.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const DEMO = params.get("demo") === "1";
const BASE = new URL("..", import.meta.url).href;

const S = {
  lang: localStorage.getItem("wf_lang") || (navigator.language || "en").slice(0, 2),
  video: null, w: 640, h: 480, detector: null, busy: false,
  lastProcessed: 0, lost: false, lostSaidAt: 0, frames: 0, fps: 0, detMs: 0,
  lastDets: [], depth: null, visionBusy: false, depthMs: 0, depthName: "", depthOn: CFG.DEPTH_ENABLED,
  names: null, namesMs: 0, namingName: "", wantSides: false, recent: [], statusText: "", lastDetsAt: 0,
  steps: null, started: false,   // null until the phone reports motion: assume walking (safer)
};
if (!LANGS[S.lang]) S.lang = "en";

const log = new EvalLog();
const tracker = new IoUTracker();
const policy = new AlertPolicy();
const still = new Stillness();
const stairGuide = new StairGuide();
const player = new Player({ lang: "en", onSay: (item) => show(item.text, item.prio === PRIO.alert) });

/* ---------------- speech language ----------------
 * Yoruba, Hausa and Igbo are spoken by WayFarer's own voices (voices/). Until a voice is
 * installed and loaded, WayFarer speaks English so that safety alerts are never silent. */
const ownVoice = new OwnVoice(BASE);
player.ownVoice = ownVoice;
function L() {
  if (!OWN_VOICE_LANGS.has(S.lang)) return S.lang;
  return ownVoice.ready && ownVoice.lang === S.lang ? S.lang : "en";
}
function alertPhrases(lang) {
  const out = [], labels = LABELS[lang] || LABELS.en;
  for (const kind of Object.keys(labels)) {
    if (kind === "_") continue;
    for (const side of ["left", "centre", "right"]) {
      out.push(phrase({ kind, side }, lang));
      if (MOVERS.has(kind)) out.push(phrase({ kind, side, approaching: true }, lang));
    }
  }
  for (const k of Object.keys(PHRASES.en)) if (/^(guide_lost|drop_|stairs_)/.test(k))
    for (const side of ["left", "centre", "right"]) out.push(stairText({ key: k, vars: { side } }, lang));
  return [...new Set(out)];
}
async function setLanguage(lang) {
  S.lang = lang; localStorage.setItem("wf_lang", lang);
  if (OWN_VOICE_LANGS.has(lang)) {
    const voices = await OwnVoice.available(BASE);
    if (!voices[lang]) {
      log.add({ type: "voice", text: `no ${lang} voice installed yet: speaking English` });
      $("voiceNote").textContent = `${LANGS[lang]}: voice not installed yet, speaking English.`;
    } else {
      $("voiceNote").textContent = `${LANGS[lang]}: loading voice…`;
      try {
        const m = await ownVoice.load(lang, voices[lang]);
        $("voiceNote").textContent = `${LANGS[lang]}: ${voices[lang].name || "WayFarer voice"}` + (m.check.ok ? "" : " (text check failed: tell the developer)");
        log.add({ type: "voice", text: `${lang} voice loaded; check ${m.check.checked - m.check.failed.length}/${m.check.checked}` });
        ownVoice.prewarm(alertPhrases(lang));
      } catch (e) {
        $("voiceNote").textContent = `${LANGS[lang]}: voice failed to load, speaking English.`;
        log.add({ type: "error", text: "voice: " + e.message });
      }
    }
  } else { ownVoice.unload(); $("voiceNote").textContent = ""; }
  player.lang = L();
}

function setModel(kind, name) { if (kind === "reading") S.readingName = name; updateModels(); }

function show(text, alert = false) {
  const el = $("say");
  el.textContent = text;
  el.className = alert ? "alert" : "";
}
function status(text, ok = true) { S.statusText = text; $("dot").className = ok ? "dot on" : "dot"; }

/* ---------------- camera ---------------- */
async function startCamera() {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: false,
    video: { facingMode: { ideal: "environment" }, width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 15 } },
  });
  const v = $("video");
  v.srcObject = stream;
  await v.play();
  S.video = v; S.w = v.videoWidth || 640; S.h = v.videoHeight || 480;
  stream.getVideoTracks()[0].addEventListener("ended", () => { S.lastProcessed = 0; });
}

/* ---------------- fast loop ---------------- */
function onFrame(nowMs, meta) {
  if (!S.started) return;
  if (!S.busy && S.detector) {
    S.busy = true;
    const tFrame = performance.now();
    // Latency is measured from camera capture when the browser reports it.
    const tCap = meta && meta.captureTime ? Math.min(meta.captureTime, tFrame) : tFrame;
    try {
      const dets = S.detector.detect(S.video, nowMs || tFrame);
      S.detMs = performance.now() - tFrame;
      S.lastDets = dets; S.lastDetsAt = tFrame;
      const tS = tFrame / 1000;
      const matched = tracker.update(dets, tS);
      const disp = S.depth && tFrame - S.depth.at < CFG.DEPTH_MAX_AGE_MS ? S.depth : null;
      let events = hazardsFromFrame(matched, disp, S.w, S.h);
      // While guiding on stairs, the rising steps are not a generic "obstacle".
      if (stairGuide.state !== "idle") events = events.filter((e) => e.kind !== "obstacle");
      still.update(S.steps, tS);
      for (const ev of policy.filter(events, tS, still.stationary(tS))) alert(ev, tCap);
      S.lastProcessed = performance.now(); S.frames++;
      drawPreview(dets);
    } catch (e) {
      console.error(e);
    } finally { S.busy = false; }
    feedVision();
  }
  schedule();
}
function schedule() {
  if (DEMO) setTimeout(() => onFrame(performance.now()), 100);
  else if (S.video.requestVideoFrameCallback) S.video.requestVideoFrameCallback((now, meta) => onFrame(now, meta));
  else requestAnimationFrame(onFrame);
}

function alert(ev, tFrame) {
  // Name what depth found, if the naming model is confident about that region.
  let text;
  if (ev.kind === "obstacle" || ev.kind === "head") {
    const name = regionName(ev.kind === "head" ? "head" : "centre");
    const k = name && kindOf(name);
    if (name && k !== "background" && k !== "stairs") {
      const label = (LABELS[L()] || LABELS.en)[name] || LABELS.en[name];
      text = ev.kind === "head" ? `${phrase(ev, L())}: ${label.toLowerCase()}` : phrase({ ...ev, kind: name }, L());
      ev = { ...ev, name };
    }
  }
  text = text || phrase(ev, L());
  player.tone(ev.side, ev.urgency);
  player.vibrate(ev.side, ev.urgency);
  player.say(text, PRIO.alert);
  guide.noteSpoken();
  ui.flash();
  S.recent.push({ kind: ev.kind, side: ev.side, urgency: ev.urgency, approaching: !!ev.approaching, label: text, t: performance.now() });
  if (S.recent.length > 12) S.recent.shift();
  const latency = performance.now() - tFrame;
  log.add({ type: "alert", kind: ev.name ? `${ev.kind}:${ev.name}` : ev.kind, side: ev.side, urgency: ev.urgency, approaching: !!ev.approaching,
    latency_ms: Math.round(latency), text });
}

/* ---------------- vision worker: depth + naming (never blocks the fast loop) ---------------- */
let worker = null, frameId = 0, lastNamesSent = 0;
function startVision() {
  if (!S.depthOn || DEMO || typeof Worker === "undefined") return;
  try { worker = new Worker(new URL("./vision-worker.js", import.meta.url), { type: "module" }); }
  catch (e) { visionOff(e); return; }
  worker.onmessage = (e) => {
    const m = e.data;
    if (m.type === "loaded") {
      S.depthName = m.depth; S.namingName = m.naming; updateModels();
      if (m.depth === "off") visionOff(m.depthError || "depth failed");
      log.add({ type: "models", text: `depth: ${m.depth}${m.depthError ? " (" + m.depthError + ")" : ""}; naming: ${m.naming}${m.namingError ? " (" + m.namingError + ")" : ""}` });
    } else if (m.type === "result") {
      const now = performance.now();
      if (m.depth) { S.depth = { ...m.depth, at: now }; S.depthMs = m.depthMs; }
      if (m.names) { S.names = { ...m.names, at: now }; S.namesMs = m.namesMs; guide.onNames(m.names); }
      S.visionBusy = false;
      onVision(now);
    } else if (m.type === "error") { if (m.stage === "load") visionOff(m.message); else S.visionBusy = false; }
  };
  worker.postMessage({ type: "load", base: BASE, preferGpu: true, depthW: CFG.DEPTH_INPUT_W, depthH: CFG.DEPTH_INPUT_H });
}
function visionOff(err) {
  console.warn("depth off:", err); S.depthOn = false; S.depthName = "off"; updateModels();
  player.say(t("no_depth", L()), PRIO.guide);
}
async function feedVision() {
  if (!worker || !S.depthName || S.depthName === "off" || S.visionBusy || !S.video) return;
  S.visionBusy = true;
  const now = performance.now();
  let crops = null;
  if (S.namingName && S.namingName !== "off" && (now - lastNamesSent > CFG.NAMES_EVERY_MS || S.wantSides)) {
    crops = { centre: CROPS.centre, head: CROPS.head, floor: CROPS.floor };
    if (S.wantSides) { crops.left = CROPS.left; crops.right = CROPS.right; S.wantSides = false; }
    Object.assign(crops, guide.extraCrops() || {});
    lastNamesSent = now;
  }
  try {
    const bmp = await createImageBitmap(S.video, { resizeWidth: CFG.VISION_INPUT_W, resizeHeight: CFG.VISION_INPUT_H });
    worker.postMessage({ type: "frame", id: ++frameId, bitmap: bmp, depth: true, crops }, [bmp]);
  } catch (e) { S.visionBusy = false; }
}

// Called on every vision result: stairs and drop-offs.
function onVision(now) {
  const tS = now / 1000;
  const geo = S.depth ? stairsFromDepth(S.depth) : null;
  const floor = S.names && now - S.names.at < 1500 && S.names.floor ? S.names.floor[0] : null;
  for (const out of stairGuide.update({ t: tS, geo, name: floor, steps: S.steps })) {
    const text = stairText(out, L());
    const alertPrio = out.prio === "alert";
    if (alertPrio || out.urgency >= 3) { player.tone(geo ? geo.side : "centre", out.urgency || 2); player.vibrate("centre", out.urgency || 2); }
    player.say(text, alertPrio ? PRIO.alert : PRIO.guide, { keep: out.key.endsWith("_edge") || out.key.endsWith("_seen") });
    if (alertPrio) { ui.flash(); if (out.key.startsWith("drop_")) S.recent.push({ kind: "drop", side: geo ? geo.side : "centre", urgency: 3, label: text.split(".")[0], t: performance.now() }); }
    log.add({ type: alertPrio ? "alert" : "guide", kind: out.key, side: geo ? geo.side : "", text, latency_ms: alertPrio && S.depth ? Math.round(now - S.depth.at + (S.depthMs || 0)) : undefined });
  }
}

// Best name for a region, if fresh and confident.
function regionName(region) {
  if (!S.names || performance.now() - S.names.at > CFG.NAMES_MAX_AGE_MS || !S.names[region]) return null;
  return confidentName(S.names[region]);
}

/* ---------------- watchdog + alive tick ---------------- */
function watchdog() {
  const now = performance.now();
  const stalled = S.started && S.detector && now - S.lastProcessed > CFG.LOST_AFTER_MS;
  if (stalled) {
    if (!S.lost) { S.lost = true; status("Guide lost", false); log.add({ type: "guide_lost" }); }
    if (Date.now() - S.lostSaidAt > 4000) { S.lostSaidAt = Date.now(); player.tone("centre", 3); player.say(t("guide_lost", L()), PRIO.alert); }
  } else if (S.lost) {
    S.lost = false; status("Watching", true); player.say(t("guide_back", L()), PRIO.guide);
  } else if (S.started && !guide.navigating() && !player.speaking && Date.now() - player.lastSpokenAt > CFG.ALIVE_TICK_S * 1000) {
    player.tick(); player.lastSpokenAt = Date.now();
  }
}
setInterval(() => { S.fps = S.frames; S.frames = 0; updateStats(); }, 1000);

/* ---------------- steps (stationary = mute static objects) ---------------- */
const stepDet = { avg: 9.81, last: 0, above: false };
function onMotion(e) {
  const a = e.accelerationIncludingGravity; if (!a || a.x == null) return;
  const mag = Math.hypot(a.x, a.y, a.z);
  stepDet.avg = 0.98 * stepDet.avg + 0.02 * mag;
  const d = mag - stepDet.avg, now = Date.now();
  if (S.steps === null) S.steps = 0;
  if (!stepDet.above && d > 1.6 && now - stepDet.last > 280) { stepDet.above = true; stepDet.last = now; S.steps++; }
  else if (stepDet.above && d < 0.4) stepDet.above = false;
}

/* ---------------- UI ---------------- */
function drawPreview(dets) {
  const c = $("preview"); if (!c || c.hidden) return;
  const g = c.getContext("2d");
  if (S.video && !DEMO) g.drawImage(S.video, 0, 0, c.width, c.height); else { g.fillStyle = "#222"; g.fillRect(0, 0, c.width, c.height); }
  const sx = c.width / S.w, sy = c.height / S.h;
  g.strokeStyle = "#ffd400"; g.lineWidth = 2; g.font = "12px sans-serif"; g.fillStyle = "#ffd400";
  for (const d of dets) {
    g.strokeRect(d.box[0] * sx, d.box[1] * sy, (d.box[2] - d.box[0]) * sx, (d.box[3] - d.box[1]) * sy);
    g.fillText(d.cls, d.box[0] * sx + 2, d.box[1] * sy + 12);
  }
  g.strokeStyle = "rgba(255,255,255,.35)"; g.lineWidth = 1;
  g.strokeRect(c.width / 3, 0, c.width / 3, c.height);
}
function updateModels() {
  $("models").textContent = `${S.detector ? S.detector.name : "—"} · depth: ${S.depthName || (S.depthOn ? "loading" : "off")} · naming: ${S.namingName || (S.depthOn ? "loading" : "off")} · reading: ${S.readingName || (DEMO ? "off (demo)" : "loading")}`;
}
function updateStats() {
  const st = log.stats();
  const kpi = (v, label) => `<div class="kpi"><b>${v}</b><span>${label}</span></div>`;
  $("kpis").innerHTML = kpi(S.fps, "fps") + kpi(st.medianLatency ?? "—", "ms alert") + kpi(st.alerts, "warnings");
  const tail = log.rows.filter((r) => ["alert", "guide", "answer", "command"].includes(r.type)).slice(-8).reverse();
  $("logTail").innerHTML = tail.map((r) => `<li class="${r.type}"><span class="t">${r.t.slice(11, 19)}</span>${(r.text || r.kind || "").replace(/[<>&]/g, "")}</li>`).join("");
  $("stats").textContent = `${S.fps} fps · detector ${S.detMs.toFixed(0)} ms · depth ${S.depthMs ? S.depthMs.toFixed(0) + " ms" : "—"} · naming ${S.namesMs ? S.namesMs.toFixed(0) + " ms" : "—"} · ` +
    `alerts ${st.alerts} · median alert ${st.medianLatency ?? "—"} ms · ${guide.status()}`;
}

async function describeAhead() {
  // Ask the worker to name the left and right too, and wait briefly for it.
  if (S.namingName && S.namingName !== "off") {
    S.wantSides = true;
    const asked = performance.now();
    while (performance.now() - asked < 1500 && !(S.names && S.names.at > asked && S.names.left)) await new Promise((r) => setTimeout(r, 50));
  }
  const items = summarise(S.lastDets, S.w, S.h);
  const seen = new Set(items.map((i) => `${i.cls}:${i.side}`));
  for (const [region, side] of [["centre", "centre"], ["left", "left"], ["right", "right"]]) {
    const name = regionName(region);
    if (name && kindOf(name) !== "background" && !seen.has(`${name}:${side}`)) items.push({ cls: name, side, height: 0 });
  }
  const text = describe(items, L());
  player.say(text, PRIO.answer);
  log.add({ type: "answer", text });
}

const guide = initGuide({ S, player, log, L, BASE, CFG, $, DEMO, setModel, show, describeAhead: () => describeAhead(), quiet: () => ui.quiet() });

// What the screen shows: mode, fresh detections, recent warnings, stairs, find arrow, room progress.
function uiState() {
  const G = guide.G, nowMs = performance.now();
  let mode = !S.started ? "loading" : S.lost ? "lost" : stairGuide.state !== "idle" ? "stairs" : G.find ? "finding" : G.nav.active ? "navigating" : "watching";
  const lang = L();
  const st = { mode, w: S.w, h: S.h, lost: S.lost, dets: nowMs - S.lastDetsAt < 700 ? S.lastDets : [], events: S.recent };
  if (mode === "loading") st.label = S.statusText;
  if (stairGuide.state !== "idle") {
    const key = stairGuide.dir === "down" ? "stairs_down" : stairGuide.dir === "escalator" ? "escalator" : "stairs_up";
    st.stairs = { dir: stairGuide.dir, side: stairGuide.side, label: (LABELS[lang] || LABELS.en)[key] || LABELS.en[key] };
  }
  if (G.find) { st.find = { bearing: G.bearing ?? null, name: findTargetName(G.findTarget, lang) }; st.findName = st.find.name; }
  if (G.nav.active) { st.navRoom = G.nav.goal.room; st.navPlace = G.nav.goal.place ? t(`place_${G.nav.goal.place}`, lang) : ""; st.navSeen = [...new Set(G.nav.seenRooms.map((r) => r[1]))]; }
  return st;
}
const ui = initUI({ $, player, L, getState: uiState, onLanguage: async (code) => { langSel.value = code; await setLanguage(code); } });

async function start() {
  if (S.started) return;
  $("start").hidden = true; $("main").hidden = false;
  await player.unlock();
  setLanguage(S.lang);   // not awaited: a voice can load in the background, English meanwhile
  player.say(t("start", L()), PRIO.guide, { keep: true });
  log.add({ type: "start", demo: DEMO, ua: navigator.userAgent.slice(0, 80) });
  try {
    if (!DEMO) await startCamera();
  } catch (e) {
    status("No camera", false); player.say(t("no_camera", L()), PRIO.alert); log.add({ type: "error", text: "camera: " + e.message });
    return;
  }
  window.addEventListener("devicemotion", onMotion);
  keepAwake();
  status("Loading models…", false); player.say(t("loading", L()), PRIO.guide);
  try {
    S.detector = DEMO ? createDemoDetector(S.w, S.h) : await createDetector(BASE);
  } catch (e) {
    console.error(e); status("Detector failed", false);
    player.say(t("no_detector", L()), PRIO.alert); log.add({ type: "error", text: "detector: " + e.message });
    return;
  }
  if (DEMO) S.depthName = S.namingName = "off (demo)";
  updateModels();
  startVision();
  S.started = true; S.lastProcessed = performance.now();
  status("Watching", true);
  player.say(t("ready", L()), PRIO.guide, { keep: true });
  ui.maybeOnboard();
  setInterval(watchdog, 250);
  guide.start();
  schedule();
}

async function keepAwake() { try { if ("wakeLock" in navigator) await navigator.wakeLock.request("screen"); } catch (e) {} }
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && S.started) keepAwake(); });

// One big target: tap = what's ahead, long press = repeat the last thing said.
let pressT = 0;
$("ahead").addEventListener("pointerdown", () => { pressT = Date.now(); });
$("ahead").addEventListener("pointerup", () => {
  if (Date.now() - pressT > 600) player.say(player.lastText || t("nothing_to_repeat", L()), PRIO.answer);
  else describeAhead();
});
$("start").addEventListener("click", start);
$("talk").addEventListener("click", () => guide.listen());
$("typed").addEventListener("submit", (e) => { e.preventDefault(); const v = $("cmd").value.trim(); if (v) { guide.command(v); $("cmd").value = ""; } });
document.querySelectorAll("#quick button[data-cmd]").forEach((b) => b.addEventListener("click", () => guide.command(b.dataset.cmd, "button")));
const langSel = $("lang");
for (const [code, name] of Object.entries(LANGS)) langSel.add(new Option(name, code, false, code === S.lang));
langSel.addEventListener("change", () => setLanguage(langSel.value));
$("export").addEventListener("click", () => log.download());
$("showPreview").addEventListener("change", (e) => { $("preview").hidden = !e.target.checked; });
if (DEMO) $("demoBadge").hidden = false;

// Offline: cache the app and models after the first visit.
if ("serviceWorker" in navigator && !params.has("nosw")) navigator.serviceWorker.register("sw.js").catch(() => {});

window.__wf = { S, log, player, policy, guide };   // for automated tests only
