/* Wayfarer AI phone client.
 *
 * Thin client: streams camera frames, tap-to-talk audio and sensors to the
 * laptop over one WebSocket, and plays back what the laptop says.
 *
 * Wire format (see server/main.py):
 *   phone -> server binary: [0x01][float64 LE client ms][JPEG]   camera frame
 *                           [0x02][WAV 16 kHz mono]               speech
 *   server -> phone binary: [0x03][priority byte][WAV]           Piper TTS (optional)
 *   JSON both ways: hello, sensors, user_said, played / hb, alert, guide, answer, heard, status
 *
 * Speech priority: alert (0) > guide (1) > answer (2). Alerts cut off any speech.
 */
"use strict";

const FPS = 8;                    // camera frames per second
const FRAME_W = 640;
const JPEG_Q = 0.6;
const LOST_AFTER_MS = 1500;       // no heartbeat (sent every 0.5 s) for this long = "Guide lost, please stop"
const MAX_BUFFERED = 256 * 1024;  // drop frames rather than queue them (keeps latency low)
const PRIO = { alert: 0, guide: 1, answer: 2 };

const $ = (id) => document.getElementById(id);
const state = {
  ws: null, connected: false, lastMsg: 0, lostSpoken: 0,
  // Said by the phone itself when the laptop is gone; the server sends the translation
  // (from server/i18n.py) on connect and on every language change.
  lost: JSON.parse(localStorage.getItem("wf_lost") || "null") || { text: "Guide lost, please stop.", lang: "en" },
  lang: localStorage.getItem("wf_lang") || (navigator.language || "en").slice(0, 2),
  video: null, stream: null, haveCamera: false, frames: 0, fpsShown: 0,
  audioCtx: null, micSource: null, recorder: null, recording: false, chunks: [], recStart: 0,
  heard: 0, lastVoice: 0,
  heading: null, steps: 0, gps: null, gpsAcc: null, wakeLock: null,
  muteTones: false, speaking: null, queue: [], demo: false,
};

/* ---------------- logging / UI ---------------- */
function log(msg) {
  const el = $("log");
  const line = new Date().toISOString().slice(11, 19) + " " + msg + "\n";
  el.textContent = (line + el.textContent).slice(0, 6000);
}
function show(text, cls) {
  $("say").innerHTML = "";
  const span = document.createElement("span");
  if (cls) span.className = cls;
  span.textContent = text;
  $("say").appendChild(span);
}

/* ---------------- speech output ---------------- */
function pickVoice(lang) {
  const voices = speechSynthesis.getVoices();
  return voices.find((v) => v.lang && v.lang.toLowerCase().startsWith(lang.toLowerCase())) || null;
}

function speak(text, prio, lang, keep) {
  if (!text) return;
  const item = { text, prio, lang: lang || state.lang, t: Date.now(), keep: !!keep };
  if (prio === PRIO.alert) {
    // Alerts interrupt everything, immediately. A key route line that was cut off
    // (start, re-route, arrival) is said again after the alert.
    state.queue = state.queue.filter((q) => q.prio !== PRIO.alert);
    const cut = state.speaking;
    if (cut && cut.keep && !cut.retried) { cut.retried = true; state.queue.push(cut); }
    speechSynthesis.cancel();
    if (state.wavPlayer) { state.wavPlayer.pause(); state.wavPlayer = null; }
    state.speaking = null;
    state.queue.unshift(item);
  } else {
    // latest guide wins, except key lines (route start, re-route, arrival, handover)
    if (prio === PRIO.guide) state.queue = state.queue.filter((q) => q.prio !== PRIO.guide || q.keep);
    state.queue.push(item);
    state.queue.sort((a, b) => a.prio - b.prio || a.t - b.t);
  }
  pump();
}

function pump() {
  if (state.speaking) return;
  const now = Date.now();
  // Drop stale navigation lines (they describe a place we have already passed).
  state.queue = state.queue.filter((q) => q.prio !== PRIO.guide || now - q.t < (q.keep ? 20000 : 6000));
  const item = state.queue.shift();
  if (!item) return;
  state.speaking = item;
  const u = new SpeechSynthesisUtterance(item.text);
  u.lang = item.lang;
  const v = pickVoice(item.lang);
  if (v) u.voice = v;
  u.rate = item.prio === PRIO.alert ? 1.25 : 1.1;
  const done = () => { if (state.speaking === item) { state.speaking = null; setTimeout(pump, 30); } };
  u.onend = done; u.onerror = done;
  // Chrome on Android sometimes drops a speak() straight after cancel(): small delay.
  setTimeout(() => speechSynthesis.speak(u), item.prio === PRIO.alert ? 40 : 0);
  // Safety net if onend never fires.
  setTimeout(done, 1500 + item.text.length * 120);
}

function playWav(buf, prio) {
  // Optional server-side Piper audio.
  const blob = new Blob([buf], { type: "audio/wav" });
  const a = new Audio(URL.createObjectURL(blob));
  if (prio === PRIO.alert) speechSynthesis.cancel();
  state.wavPlayer = a;
  a.play().catch(() => {});
}

/* ---------------- tones + vibration ---------------- */
function tone(side, urgency) {
  if (state.muteTones || !state.audioCtx) return;
  const ctx = state.audioCtx;
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  const pan = ctx.createStereoPanner ? ctx.createStereoPanner() : null;
  osc.type = "square";
  osc.frequency.value = urgency >= 3 ? 1046 : urgency === 2 ? 784 : 587;
  const t0 = ctx.currentTime, len = urgency >= 3 ? 0.09 : 0.14;
  gain.gain.setValueAtTime(0.0001, t0);
  gain.gain.exponentialRampToValueAtTime(0.5, t0 + 0.01);
  gain.gain.exponentialRampToValueAtTime(0.0001, t0 + len);
  let node = osc.connect(gain);
  if (pan) { pan.pan.value = side === "left" ? -1 : side === "right" ? 1 : 0; node = gain.connect(pan); }
  node.connect(ctx.destination);
  osc.start(t0); osc.stop(t0 + len + 0.02);
  if (urgency >= 3) { // double beep for urgent
    const o2 = ctx.createOscillator(); o2.type = "square"; o2.frequency.value = osc.frequency.value;
    const g2 = ctx.createGain(); g2.gain.setValueAtTime(0.0001, t0 + 0.13);
    g2.gain.exponentialRampToValueAtTime(0.5, t0 + 0.14); g2.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.22);
    o2.connect(g2); (pan ? g2.connect(pan) : g2.connect(ctx.destination));
    o2.start(t0 + 0.13); o2.stop(t0 + 0.25);
  }
}
function vibrate(pattern) { try { navigator.vibrate && navigator.vibrate(pattern); } catch (e) {} }
function beep(freq, len) {
  if (!state.audioCtx) return;
  const ctx = state.audioCtx, o = ctx.createOscillator(), g = ctx.createGain();
  o.frequency.value = freq; g.gain.value = 0.25; o.connect(g); g.connect(ctx.destination);
  o.start(); o.stop(ctx.currentTime + len);
}

/* ---------------- WebSocket ---------------- */
function connect() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws`);
  ws.binaryType = "arraybuffer";
  state.ws = ws;
  ws.onopen = () => {
    state.connected = true; state.lastMsg = Date.now(); state.lostSpoken = 0;
    $("dot").classList.add("on"); $("conn").textContent = "connected";
    $("talk").classList.remove("lost");
    send({ type: "hello", lang: state.lang, ua: navigator.userAgent, camera: state.haveCamera });
    log("connected");
  };
  ws.onmessage = (ev) => {
    state.lastMsg = Date.now();
    if (typeof ev.data !== "string") {
      const bytes = new Uint8Array(ev.data);
      if (bytes[0] === 3) playWav(ev.data.slice(2), bytes[1]);
      return;
    }
    let m; try { m = JSON.parse(ev.data); } catch (e) { return; }
    onMessage(m);
  };
  ws.onclose = () => {
    if (state.connected) { log("disconnected"); guideLost(); }   // a dropped socket is certain: say it now
    state.connected = false;
    $("dot").classList.remove("on"); $("conn").textContent = "reconnecting…";
    setTimeout(connect, 1000);
  };
  ws.onerror = () => {};
}
function send(obj) { if (state.ws && state.ws.readyState === 1) state.ws.send(JSON.stringify(obj)); }

function onMessage(m) {
  switch (m.type) {
    case "hb": break;
    case "status":
      state.demo = !!m.demo;
      $("mode").textContent = (m.demo ? "DEMO " : "") + (m.models || "");
      break;
    case "alert":
      tone(m.side, m.urgency || 2);
      vibrate(m.urgency >= 3 ? [180, 80, 180] : [150]);
      speak(m.say, PRIO.alert, m.lang);
      show(m.say, "alert");
      log("ALERT " + m.say);
      if (m.frame_t) {
        const lat = Date.now() - m.frame_t;
        $("lat").textContent = lat + " ms";
        send({ type: "played", kind: "alert", frame_t: m.frame_t, now: Date.now(), latency_ms: lat });
      }
      break;
    case "guide":
      if (!m.piper) speak(m.say, PRIO.guide, m.lang, m.keep);
      show(m.say); log("GUIDE " + m.say);
      if (m.vibrate) vibrate(m.vibrate);
      break;
    case "answer":
      if (!m.piper) speak(m.say, PRIO.answer, m.lang);
      show(m.say); log("ANSWER " + m.say);
      break;
    case "lang":
      state.lang = m.lang; $("lang").value = m.lang; localStorage.setItem("wf_lang", m.lang);
      break;
    case "phrases":
      if (m.phrases && m.phrases.guide_lost) {
        state.lost = { text: m.phrases.guide_lost, lang: m.lang || "en" };
        localStorage.setItem("wf_lost", JSON.stringify(state.lost));
      }
      break;
    case "heard":
      log("heard: " + m.text); show("“" + m.text + "”");
      break;
    case "stats":
      $("fps").textContent = (m.fps || 0).toFixed(1) + " fps";
      break;
  }
}

/* Watchdog: the server sends a heartbeat every 0.5 s. */
function guideLost() {
  if (!state.started) return;
  $("talk").classList.add("lost");
  if (Date.now() - state.lostSpoken > 8000) {   // repeat every 8 s while lost
    state.lostSpoken = Date.now();
    vibrate([600, 200, 600]);
    speak(state.lost.text, PRIO.alert, state.lost.lang);
    show(state.lost.text, "alert");
  }
}
setInterval(() => {   // only once the socket has been opened: start-up (camera, mic) can take a while
  if (state.started && state.ws && Date.now() - state.lastMsg > LOST_AFTER_MS) guideLost();
}, 200);

/* ---------------- camera ---------------- */
async function startCamera() {
  try {
    state.stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: "environment" }, width: { ideal: 640 }, height: { ideal: 480 },
               frameRate: { ideal: 15 } },
      audio: false,
    });
    state.video = $("video");
    state.video.srcObject = state.stream;
    await state.video.play().catch(() => {});
    state.haveCamera = true;
    log("camera on");
  } catch (e) {
    state.haveCamera = false;
    log("no camera (" + e.name + "): sending test frames");
  }
}

const canvas = document.createElement("canvas");
let sending = false;
function grabFrame() {
  if (!state.connected || sending) return;
  if (state.ws.bufferedAmount > MAX_BUFFERED) return; // network is behind: skip this frame
  const ctx = canvas.getContext("2d");
  const v = state.video;
  if (state.haveCamera && v && v.videoWidth) {
    const h = Math.round(FRAME_W * v.videoHeight / v.videoWidth);
    if (canvas.width !== FRAME_W || canvas.height !== h) { canvas.width = FRAME_W; canvas.height = h; }
    ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
  } else {
    // Synthetic frame so the pipeline still runs on a desktop browser / demo mode.
    canvas.width = 640; canvas.height = 480;
    const t = Date.now() / 1000;
    ctx.fillStyle = `hsl(${(t * 20) % 360},30%,40%)`; ctx.fillRect(0, 0, 640, 480);
    ctx.fillStyle = "#fff"; ctx.font = "48px sans-serif"; ctx.fillText("TEST FRAME " + t.toFixed(1), 40, 250);
  }
  $("preview").getContext("2d").drawImage(canvas, 0, 0, 96, 72);
  const t = Date.now();
  sending = true;
  canvas.toBlob(async (blob) => {
    try {
      if (!blob || !state.connected) return;
      const jpg = new Uint8Array(await blob.arrayBuffer());
      const buf = new ArrayBuffer(9 + jpg.length);
      const dv = new DataView(buf);
      dv.setUint8(0, 1); dv.setFloat64(1, t, true);
      new Uint8Array(buf, 9).set(jpg);
      state.ws.send(buf);
      state.frames++;
    } finally { sending = false; }
  }, "image/jpeg", JPEG_Q);
}

/* ---------------- microphone: tap to talk -> 16 kHz WAV ---------------- */
async function startMic() {
  try {
    const s = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
    state.micSource = state.audioCtx.createMediaStreamSource(s);
    const proc = state.audioCtx.createScriptProcessor(4096, 1, 1);
    proc.onaudioprocess = (e) => {
      if (!state.recording) return;
      const data = e.inputBuffer.getChannelData(0);
      state.chunks.push(new Float32Array(data));
      // Tiny end-of-speech detector: stop after ~1.2 s of quiet once speech was heard.
      let rms = 0; for (let i = 0; i < data.length; i++) rms += data[i] * data[i];
      rms = Math.sqrt(rms / data.length);
      const now = Date.now();
      if (rms > 0.02) { state.heard++; state.lastVoice = now; }
      if ((state.heard > 2 && now - state.lastVoice > 1200) || now - state.recStart > 8000) stopRecording();
    };
    state.micSource.connect(proc);
    const sink = state.audioCtx.createGain(); sink.gain.value = 0;
    proc.connect(sink); sink.connect(state.audioCtx.destination);
    log("mic on");
  } catch (e) { log("no microphone (" + e.name + "): use typed commands"); }
}

function startRecording() {
  if (!state.micSource) { speak("Microphone not available.", PRIO.answer); return; }
  speechSynthesis.cancel(); state.speaking = null; state.queue = state.queue.filter((q) => q.prio === PRIO.alert); // barge-in
  state.chunks = []; state.heard = 0; state.recStart = Date.now(); state.lastVoice = Date.now();
  state.recording = true;
  $("talk").classList.add("recording"); $("talk").textContent = "LISTENING…";
  beep(880, 0.08); vibrate(40);
}
function stopRecording() {
  if (!state.recording) return;
  state.recording = false;
  $("talk").classList.remove("recording"); $("talk").textContent = "TAP TO TALK";
  beep(440, 0.08);
  const wav = encodeWav(state.chunks, state.audioCtx.sampleRate, 16000);
  state.chunks = [];
  if (!wav || !state.connected) return;
  const out = new Uint8Array(1 + wav.byteLength);
  out[0] = 2; out.set(new Uint8Array(wav), 1);
  state.ws.send(out.buffer);
  log("sent " + (wav.byteLength / 32000).toFixed(1) + " s of audio");
}

function encodeWav(chunks, inRate, outRate) {
  let n = 0; for (const c of chunks) n += c.length;
  if (n < inRate * 0.3) return null;
  const all = new Float32Array(n); let o = 0;
  for (const c of chunks) { all.set(c, o); o += c.length; }
  const ratio = inRate / outRate, len = Math.floor(n / ratio);
  const pcm = new Int16Array(len);
  for (let i = 0; i < len; i++) {  // box-filter downsample
    const a = Math.floor(i * ratio), b = Math.min(n, Math.floor((i + 1) * ratio));
    let s = 0; for (let j = a; j < b; j++) s += all[j];
    const v = Math.max(-1, Math.min(1, s / Math.max(1, b - a)));
    pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + pcm.byteLength), dv = new DataView(buf);
  const w = (off, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(off + i, s.charCodeAt(i)); };
  w(0, "RIFF"); dv.setUint32(4, 36 + pcm.byteLength, true); w(8, "WAVE"); w(12, "fmt ");
  dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true);
  dv.setUint32(24, outRate, true); dv.setUint32(28, outRate * 2, true);
  dv.setUint16(32, 2, true); dv.setUint16(34, 16, true); w(36, "data");
  dv.setUint32(40, pcm.byteLength, true);
  new Int16Array(buf, 44).set(pcm);
  return buf;
}

/* ---------------- sensors: heading, steps, GPS ---------------- */
// Step detector: peaks in acceleration magnitude above a threshold, >= 280 ms apart.
const stepDet = { avg: 9.81, last: 0, above: false };
function onMotion(e) {
  const a = e.accelerationIncludingGravity; if (!a || a.x == null) return;
  const mag = Math.sqrt(a.x * a.x + a.y * a.y + a.z * a.z);
  stepDet.avg = 0.98 * stepDet.avg + 0.02 * mag;   // slow baseline (gravity)
  const d = mag - stepDet.avg, now = Date.now();
  if (!stepDet.above && d > 1.6 && now - stepDet.last > 280) { stepDet.above = true; stepDet.last = now; state.steps++; }
  else if (stepDet.above && d < 0.4) stepDet.above = false;
}
// Compass heading of the BACK CAMERA (the way a chest-mounted phone faces), from the
// W3C device orientation angles. Plain (360 - alpha) is the heading of the phone's top
// edge, which is meaningless when the phone stands upright on the chest.
function cameraHeading(alpha, beta, gamma) {
  const r = Math.PI / 180, a = alpha * r, b = beta * r, g = gamma * r;
  const x = -Math.cos(a) * Math.sin(g) - Math.sin(a) * Math.sin(b) * Math.cos(g);
  const y = -Math.sin(a) * Math.sin(g) + Math.cos(a) * Math.sin(b) * Math.cos(g);
  if (Math.hypot(x, y) < 0.3) return (360 - alpha) % 360;        // phone lying flat
  return (Math.atan2(x, y) / r + 360) % 360;
}
function onOrientation(e) {
  let h = null;
  if (typeof e.webkitCompassHeading === "number") h = e.webkitCompassHeading;        // iOS
  else if (typeof e.alpha === "number" && (e.absolute || e.type === "deviceorientationabsolute" || state.heading == null))
    h = cameraHeading(e.alpha, e.beta || 0, e.gamma || 0);
  if (h == null) return;
  if (state.heading == null) state.heading = Math.round(h);
  else {                                     // light smoothing on the circle
    const d = ((h - state.heading + 540) % 360) - 180;
    state.heading = Math.round((state.heading + 0.3 * d + 360) % 360);
  }
}
async function startSensors() {
  try {
    if (typeof DeviceMotionEvent !== "undefined" && DeviceMotionEvent.requestPermission) await DeviceMotionEvent.requestPermission();
    if (typeof DeviceOrientationEvent !== "undefined" && DeviceOrientationEvent.requestPermission) await DeviceOrientationEvent.requestPermission();
  } catch (e) {}
  window.addEventListener("devicemotion", onMotion);
  if ("ondeviceorientationabsolute" in window) window.addEventListener("deviceorientationabsolute", onOrientation);
  else window.addEventListener("deviceorientation", onOrientation);
  if (navigator.geolocation) {
    navigator.geolocation.watchPosition(
      (p) => { state.gps = [p.coords.latitude, p.coords.longitude]; state.gpsAcc = p.coords.accuracy; },
      () => {}, { enableHighAccuracy: true, maximumAge: 2000 });
  }
  setInterval(() => send({ type: "sensors", t: Date.now() / 1000, gps: state.gps, gps_acc_m: state.gpsAcc,
                           heading_deg: state.heading, steps: state.steps }), 1000);
}
async function keepAwake() {
  try { if ("wakeLock" in navigator) state.wakeLock = await navigator.wakeLock.request("screen"); } catch (e) {}
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") keepAwake(); });

/* ---------------- start-up ---------------- */
async function start() {
  state.started = true;
  state.lastMsg = Date.now();
  $("start").style.display = "none"; $("main").style.display = "flex";
  state.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  await state.audioCtx.resume().catch(() => {});
  speechSynthesis.getVoices();
  $("lang").value = state.lang;
  speak("Wayfarer is starting. Wayfarer adds to your cane. It does not replace it. " +
        "Tap the screen to talk.", PRIO.guide, "en");
  await startCamera();
  await startMic();
  await startSensors();
  keepAwake();
  state.lastMsg = Date.now();
  connect();
  setInterval(grabFrame, 1000 / FPS);
  setInterval(() => { send({ type: "client_fps", fps: state.frames }); state.frames = 0; }, 1000);
}

$("start").addEventListener("click", start);
$("talk").addEventListener("click", () => (state.recording ? stopRecording() : startRecording()));
$("typed").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("cmd").value.trim(); if (!text) return;
  send({ type: "user_said", text, lang: state.lang }); log("typed: " + text); $("cmd").value = "";
});
document.querySelectorAll("#quick button[data-cmd]").forEach((b) =>
  b.addEventListener("click", () => { send({ type: "user_said", text: b.dataset.cmd, lang: "en" }); log("typed: " + b.dataset.cmd); }));
$("lang").addEventListener("change", (e) => {
  state.lang = e.target.value; localStorage.setItem("wf_lang", state.lang);
  send({ type: "set_lang", lang: state.lang });
});
$("mute").addEventListener("click", () => { state.muteTones = !state.muteTones; $("mute").textContent = state.muteTones ? "Unmute tones" : "Mute tones"; });

/* ---------------- Bluetooth click button (P1) ----------------
 * Cheap Bluetooth buttons and presentation clickers act as a keyboard.
 * One press: "what's in front of me?"  Double press: repeat the last thing said.
 * (Volume keys cannot be read by a web page; pick a button that sends Enter / Page Down / media keys.)
 */
const CLICK_KEYS = new Set(["Enter", " ", "PageDown", "PageUp", "ArrowDown", "ArrowUp", "ArrowRight",
                            "ArrowLeft", "MediaPlayPause", "MediaTrackNext", "MediaTrackPrevious"]);
let clickTimer = null;
document.addEventListener("keydown", (e) => {
  if (!state.started || !CLICK_KEYS.has(e.key) || e.repeat) return;
  if (document.activeElement && ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
  e.preventDefault();
  if (clickTimer) {                       // second press within 400 ms
    clearTimeout(clickTimer); clickTimer = null;
    send({ type: "user_said", text: "repeat", lang: "en" }); log("button: double press");
  } else {
    clickTimer = setTimeout(() => {
      clickTimer = null;
      send({ type: "user_said", text: "What's in front of me?", lang: "en" }); log("button: press");
    }, 400);
  }
});
