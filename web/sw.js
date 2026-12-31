// Service worker: makes WayFarer work offline (airplane mode) after the first visit.
// The app shell and detector are cached at install; the depth model and runtimes are
// cached the first time they are used (cache-first for everything after that).
const VERSION = "wayfarer-v2-4";
const SHELL = [
  "./", "index.html", "style.css", "manifest.webmanifest", "icon.svg",
  "js/app.js", "js/config.js", "js/hazards.js", "js/alerts.js", "js/phrases.js", "js/player.js",
  "js/detector.js", "js/vision-worker.js", "js/evallog.js", "js/stairs.js", "js/vocab.js", "js/phrases_ng.js", "js/piper.js", "js/voice.js", "js/voice-worker.js", "js/guide.js", "js/signs.js", "js/ocr.js", "js/ocr-worker.js", "js/navigator.js", "js/nav_phrases.js", "js/intent.js", "js/posture.js", "js/find.js", "js/phrases_extra.js", "js/ui.js", "js/radar.js", "js/settings.js",
  "vendor/mediapipe/vision_bundle.mjs", "models/efficientdet_lite0.tflite",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  const path = url.pathname;
  const isApp = /\/(index\.html|js\/[^/]+\.js|style\.css)$/.test(path) || path.endsWith("/");
  if (isApp) {
    // App code: network first (so updates arrive), cache when offline.
    e.respondWith(fetch(e.request).then((r) => { const copy = r.clone(); caches.open(VERSION).then((c) => c.put(e.request, copy)); return r; })
      .catch(() => caches.match(e.request, { ignoreSearch: true })));
  } else {
    // Models, wasm, vendor: cache first (large and versioned).
    e.respondWith(caches.match(e.request, { ignoreSearch: true }).then((hit) => hit || fetch(e.request).then((r) => {
      if (r.ok) { const copy = r.clone(); caches.open(VERSION).then((c) => c.put(e.request, copy)); }
      return r;
    })));
  }
});
