// Guidance features on top of the safety loop (app.js):
//   - reading signs and room numbers (OCR worker) and "take me to room 204" (navigator)
//   - voice and typed commands
//   - phone-position check and automatic torch in low light
//   - "find the door / exit / a chair" beeping guide
// None of this is on the safety path: alerts never wait for it, and alerts interrupt its speech.
import { PRIO } from "./alerts.js";
import { t, findText } from "./phrases.js";
import { observationFromOcr, Confirmer } from "./signs.js";
import { Navigator, ARRIVE_VIBRATE } from "./navigator.js";
import { parseIntent } from "./intent.js";
import { PostureMonitor, frameStats } from "./posture.js";
import { FindGuide, locate, STRIPS } from "./find.js";
import { boxCloseness, floorReference } from "./hazards.js";

const SR_LANG = { en: "en-NG", fr: "fr-FR", es: "es-ES", pt: "pt-PT", de: "de-DE", ar: "ar-SA", yo: "yo-NG", ha: "ha-NG", ig: "ig-NG" };

export function initGuide(app) {
  const { S, player, log, L, BASE, CFG, $ } = app;
  const G = {
    nav: new Navigator("en"), confirmer: new Confirmer(), posture: new PostureMonitor(),
    ocr: null, ocrReady: false, ocrBusy: false, ocrMs: 0, lastOcr: 0, readPending: false, lastObs: null, lastObsAt: 0,
    find: null, findTarget: null, beep: null, lastBeep: 0, lastStrips: null, lastStripsAt: 0,
    torch: "unknown", rotation: 0, beta: null, gamma: null,
  };
  const now = () => performance.now() / 1000;

  function say(text, prio = PRIO.guide, opts = {}) {
    player.say(text, prio, opts);
    log.add({ type: prio === PRIO.alert ? "alert" : prio === PRIO.guide ? "guide" : "answer", kind: opts.kind || "", text });
  }

  /* ---------------- OCR (reading signs and room numbers) ---------------- */
  function startOcr() {
    if (app.DEMO || typeof Worker === "undefined") return;
    try { G.ocr = new Worker(new URL("./ocr-worker.js", import.meta.url), { type: "module" }); } catch (e) { return; }
    G.ocr.onmessage = (e) => {
      const m = e.data;
      if (m.type === "loaded") { G.ocrReady = true; app.setModel("reading", `PP-OCRv4 mobile, ${m.chars} chars`); }
      else if (m.type === "text") { G.ocrBusy = false; G.ocrMs = m.ms; onText(m.items, m.w, m.h); }
      else if (m.type === "error") {
        G.ocrBusy = false;
        if (m.stage === "load") { app.setModel("reading", "off"); log.add({ type: "error", text: "ocr: " + m.message }); }
      }
    };
    G.ocr.postMessage({ type: "load", base: BASE });
  }
  // Read when it helps: navigating, finding a sign target, or asked. Prefer a steady phone (sharper image).
  function wantOcr() {
    const findSigns = G.find && ["exit", "stairs", "lift"].includes(G.findTarget);
    return G.readPending || G.nav.active || findSigns;
  }
  async function feedOcr() {
    if (!G.ocrReady || G.ocrBusy || !S.video || !wantOcr()) return;
    const tt = performance.now(), steady = G.rotation < 60;
    if (tt - G.lastOcr < (steady ? CFG.OCR_EVERY_MS : CFG.OCR_EVERY_MS * 2.5) && !G.readPending) return;
    G.ocrBusy = true; G.lastOcr = tt;
    try {
      const bmp = await createImageBitmap(S.video);        // full resolution: small text needs it
      G.ocr.postMessage({ type: "read", id: Date.now(), bitmap: bmp, maxSide: CFG.OCR_MAX_SIDE }, [bmp]);
    } catch (e) { G.ocrBusy = false; }
  }
  function onText(items, w, h) {
    const tS = now();
    const obs = G.confirmer.push(observationFromOcr(items, w, h, { minConf: CFG.OCR_MIN_CONF, t: tS }));
    G.lastObs = obs; G.lastObsAt = tS;
    if (items.length) log.add({ type: "ocr", text: items.map((i) => i.text).join(" | ").slice(0, 200), latency_ms: Math.round(G.ocrMs) });
    if (G.readPending) {
      G.readPending = false;
      const lines = [...obs.signs.map((s) => G.nav.signText(s)), ...[...obs.doors, ...obs.unconfirmed].map((d) => t("door_read", L(), { room: d.label, side: G.nav.side(d.side) }))];
      say(lines.length ? lines.slice(0, 3).join(" ") : t("no_signs", L()), PRIO.answer);
    }
    if (G.nav.active) for (const o of G.nav.update(obs, tS)) navSay(o);
  }
  function navSay(o) {
    if (o.vibrate) { try { navigator.vibrate(o.vibrate); } catch (_) {} }
    say(o.say, PRIO.guide, { keep: !!o.vibrate || /^(Okay|D'accord)/.test(o.say), kind: "nav" });
    if (G.nav.arrived) setTorch(false);
  }

  /* ---------------- commands (voice or typed) ---------------- */
  function command(text, source = "typed") {
    const it = parseIntent(text);
    log.add({ type: "command", kind: it.intent, text: `${source}: ${text}` });
    G.nav.lang = L();
    switch (it.intent) {
      case "go_to":
        stopFind(false);
        if (!G.ocrReady && !app.DEMO) say(t("no_ocr", L()), PRIO.answer);
        for (const o of G.nav.start(it, now())) navSay(o);
        break;
      case "find": startFind(it.target); break;
      case "stop":
        if (G.find) stopFind(true);
        if (G.nav.active) { G.nav.stop(); say(t("stopped", L())); }
        setTorch(false);
        break;
      case "resume": if (G.nav.goal.room || G.nav.goal.place || G.nav.goal.floor != null) { G.nav.active = true; say(t("resumed", L())); } break;
      case "repeat": say(player.lastText || t("nothing_to_repeat", L()), PRIO.answer); break;
      case "describe": app.describeAhead(); break;
      case "read_signs": G.readPending = true; say(t("reading", L()), PRIO.answer); feedOcr(); break;
      case "where": say(G.nav.lastInstruction || t("where_none", L()), PRIO.answer); break;
      case "help": default: say(t("not_understood", L()), PRIO.answer);
    }
  }

  let recog = null;
  function listen() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { say(t("no_voice_input", L()), PRIO.answer); return; }
    if (recog) { try { recog.abort(); } catch (_) {} }
    player.queue = player.queue.filter((q) => q.prio === PRIO.alert);     // barge-in: stop talking
    if (player.synth) player.synth.cancel(); player.stopOwn(); player.speaking = null;
    recog = new SR();
    recog.lang = SR_LANG[S.lang] || "en-NG"; recog.interimResults = false; recog.maxAlternatives = 1;
    try { recog.processLocally = true; } catch (_) {}      // on-device where Chrome supports it
    $("talk").classList.add("on");
    recog.onresult = (e) => { const text = e.results[0][0].transcript; app.show("“" + text + "”"); command(text, "voice"); };
    recog.onerror = (e) => { if (e.error === "no-speech") say(t("heard_nothing", L()), PRIO.answer); else if (e.error !== "aborted") say(t("no_voice_input", L()), PRIO.answer); };
    recog.onend = () => $("talk").classList.remove("on");
    try { recog.start(); } catch (e) { $("talk").classList.remove("on"); }
  }

  /* ---------------- phone position and light ---------------- */
  window.addEventListener("deviceorientation", (e) => { G.beta = e.beta; G.gamma = e.gamma; });
  window.addEventListener("devicemotion", (e) => {
    const r = e.rotationRate; if (r) G.rotation = 0.8 * G.rotation + 0.2 * Math.hypot(r.alpha || 0, r.beta || 0, r.gamma || 0);
  });
  const lightCanvas = typeof OffscreenCanvas !== "undefined" ? new OffscreenCanvas(32, 24) : null;
  async function setTorch(on) {
    const track = S.video && S.video.srcObject && S.video.srcObject.getVideoTracks()[0];
    if (!track || G.torch === "unsupported") return false;
    if (!on && G.torch !== "on") return false;
    try { await track.applyConstraints({ advanced: [{ torch: on }] }); G.torch = on ? "on" : "off"; if (!on) G.posture.torchAsked = false; return true; }
    catch (_) { if (on) G.torch = "unsupported"; return false; }
  }
  function checkTorchSupport() {
    const track = S.video && S.video.srcObject && S.video.srcObject.getVideoTracks()[0];
    try { G.torch = track && track.getCapabilities && track.getCapabilities().torch ? "off" : "unsupported"; } catch (_) { G.torch = "unsupported"; }
  }
  function postureTick() {
    const tS = now();
    for (const o of G.posture.updatePose(G.beta, G.gamma, tS)) say(t(o.key, L()), PRIO.guide, { kind: o.key });
    if (lightCanvas && S.video && !app.DEMO && S.video.readyState >= 2) {
      const g = lightCanvas.getContext("2d"); g.drawImage(S.video, 0, 0, 32, 24);
      const st = frameStats(g.getImageData(0, 0, 32, 24).data);
      const needLight = G.nav.active || G.find || G.readPending;     // torch only when reading/finding helps
      const r = G.posture.updateLight(st, tS, needLight ? G.torch : "n/a");
      if (r.torchOn) setTorch(true).then((ok) => { if (ok) say(t("torch_on", L()), PRIO.guide); else say(t("dark_no_torch", L()), PRIO.guide); });
      for (const o of r.say) if (o.key !== "torch_on") say(t(o.key, L()), o.prio === "alert" ? PRIO.alert : PRIO.guide, { kind: o.key });
    }
  }

  /* ---------------- find the door / exit / a chair ---------------- */
  function startFind(target) {
    G.nav.stop(); G.find = new FindGuide(target); G.findTarget = target; G.beep = null;
    say(findText({ key: "find_start" }, target, L()), PRIO.guide, { kind: "find" });
  }
  function stopFind(spoken) {
    if (!G.find) return;
    G.find = null; G.findTarget = null; G.beep = null;
    if (spoken) say(t("find_stopped", L()));
  }
  function closeAt([x0, x1]) {
    if (!S.depth || performance.now() - S.depth.at > CFG.DEPTH_MAX_AGE_MS) return false;
    const c = boxCloseness(S.depth, [x0 * S.w, 0.2 * S.h, x1 * S.w, 0.8 * S.h], S.w, S.h, floorReference(S.depth));
    return c != null && c >= CFG.DEPTH_NEAR_RATIO;
  }
  function findTick() {
    if (!G.find) return;
    const tS = now();
    const strips = G.lastStrips && tS - G.lastStripsAt < 1.5 ? G.lastStrips : null;
    const signs = G.lastObs && tS - G.lastObsAt < 3 ? G.lastObs.signs : [];
    const c = locate(G.findTarget, { dets: S.lastDets, w: S.w, h: S.h, strips, signs, closeAt });
    G.bearing = c ? c.bearing : null;
    const r = G.find.update(c, tS);
    G.beep = r.beep;
    for (const o of r.say) {
      if (o.arrive) { try { navigator.vibrate(ARRIVE_VIBRATE); } catch (_) {} }
      say(findText(o, G.findTarget, L()), PRIO.guide, { kind: "find:" + o.key });
    }
    if (r.done) { G.find = null; G.findTarget = null; G.beep = null; setTorch(false); }
  }
  setInterval(() => {         // beeper: never over speech of an alert
    if (!G.beep || (player.speaking && player.speaking.prio === PRIO.alert)) return;
    const tt = performance.now();
    if (tt - G.lastBeep >= G.beep.intervalMs) { G.lastBeep = tt; player.blip(G.beep.freq, G.beep.pan); }
  }, 30);

  /* ---------------- hooks for app.js ---------------- */
  return {
    G, command, listen,
    start() { startOcr(); checkTorchSupport(); setInterval(postureTick, 250); setInterval(findTick, 250);
      setInterval(() => {
        feedOcr();
        if (!G.nav.active) return;
        G.nav.lang = L();
        // Quiet setting: the silence guard becomes a soft tick instead of words (never silent > 5 s).
        for (const o of G.nav.tick(now())) { if (app.quiet && app.quiet()) { player.tick(); log.add({ type: "guide", kind: "tick", text: o.say }); } else navSay(o); }
      }, 250); },
    // Extra crops for the naming model: 5 strips while finding a named target.
    extraCrops() {
      if (!G.find || !["door", "exit", "stairs", "lift", "dustbin", "table"].includes(G.findTarget)) return null;
      const c = {}; STRIPS.forEach(([a, b], i) => { c[`strip${i}`] = [a, 0.05, b, 0.95]; }); return c;
    },
    onNames(names) { if (names.strip0) { G.lastStrips = STRIPS.map((_, i) => names[`strip${i}`] || []); G.lastStripsAt = now(); } },
    noteSpoken() { G.nav.noteSpoken(now()); },
    navigating() { return G.nav.active || !!G.find; },
    status() { return `reading ${G.ocrMs ? G.ocrMs.toFixed(0) + " ms" : "—"} · torch ${G.torch}${G.nav.active ? " · navigating" : ""}${G.find ? " · finding " + G.findTarget : ""}`; },
  };
}
