// WayFarer's own voices (Yoruba, Hausa, Igbo, Nigerian English), main-thread side.
// voices/manifest.json lists installed voices: {"yo": {"name", "model", "config", "licence"}}.
// Alert and stair phrases are synthesised in the background at load, so alerts play instantly.

export class OwnVoice {
  constructor(base) { this.base = base; this.worker = null; this.lang = null; this.ready = false; this.cache = new Map(); this.pending = new Map(); this.id = 0; this.info = null; }

  static async available(base) {
    try { const r = await fetch(new URL("voices/manifest.json", base)); return r.ok ? await r.json() : {}; } catch (_) { return {}; }
  }

  async load(lang, info) {
    this.unload();
    this.lang = lang; this.info = info;
    this.worker = new Worker(new URL("./voice-worker.js", import.meta.url), { type: "module" });
    return new Promise((resolve, reject) => {
      this.worker.onmessage = (e) => {
        const m = e.data;
        if (m.type === "loaded") { this.ready = true; this.sampleRate = m.sampleRate; this.check = m.check; resolve(m); }
        else if (m.type === "audio") { const p = this.pending.get(m.id); if (p) { this.pending.delete(m.id); p.resolve(m.audio); } }
        else if (m.type === "error") {
          if (m.stage === "load") reject(new Error(m.message));
          const p = this.pending.get(m.id); if (p) { this.pending.delete(m.id); p.reject(new Error(m.message)); }
        }
      };
      this.worker.postMessage({ type: "load", base: this.base, lang, model: info.model, config: info.config });
    });
  }

  unload() { if (this.worker) this.worker.terminate(); this.worker = null; this.ready = false; this.cache.clear(); this.pending.clear(); }

  synth(text) {
    if (this.cache.has(text)) return Promise.resolve(this.cache.get(text));
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve: (a) => { this.remember(text, a); resolve(a); }, reject });
      this.worker.postMessage({ type: "say", id, text });
    });
  }

  remember(text, audio) {
    this.cache.set(text, audio);
    if (this.cache.size > 400) this.cache.delete(this.cache.keys().next().value);
  }

  async prewarm(texts) { for (const t of texts) { if (!this.ready) return; try { await this.synth(t); } catch (_) {} } }
}
