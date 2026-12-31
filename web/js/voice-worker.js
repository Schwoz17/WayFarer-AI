// Voice worker: runs a WayFarer Piper voice (ONNX) with ONNX Runtime Web, off the main thread.
// In:  {type:"load", base, lang, model, config}  {type:"say", id, text}
// Out: {type:"loaded", lang, sampleRate, check} {type:"audio", id, audio: Float32Array, ms} {type:"error"}
import { textToIds, verifyVoice, sentences, spellDigits } from "./piper.js";

let ort = null, session = null, config = null;

async function loadOrt(base) {
  for (const f of ["ort.wasm.min.mjs", "ort.min.mjs", "ort.all.min.mjs"]) {
    try {
      const m = await import(new URL(`vendor/ort/${f}`, base).href);
      const o = m.default || m;
      o.env.wasm.wasmPaths = new URL("vendor/ort/", base).href;
      return o;
    } catch (_) {}
  }
  throw new Error("ONNX Runtime Web not found in vendor/ort");
}

async function synth(text) {
  const parts = [];
  const inf = config.inference || {};
  for (const s of sentences(spellDigits(text, config.wf_lang || "en"))) {
    const ids = textToIds(s, config);
    const input = new ort.Tensor("int64", BigInt64Array.from(ids.map(BigInt)), [1, ids.length]);
    const feeds = {
      input,
      input_lengths: new ort.Tensor("int64", BigInt64Array.from([BigInt(ids.length)]), [1]),
      scales: new ort.Tensor("float32", Float32Array.from([inf.noise_scale ?? 0.667, inf.length_scale ?? 1, inf.noise_w ?? 0.8]), [3]),
    };
    if (config.num_speakers > 1) feeds.sid = new ort.Tensor("int64", BigInt64Array.from([0n]), [1]);
    const out = await session.run(feeds);
    parts.push(out[Object.keys(out)[0]].data);
    parts.push(new Float32Array(Math.round((config.audio?.sample_rate || 22050) * 0.12)));   // short pause
  }
  const n = parts.reduce((a, p) => a + p.length, 0), audio = new Float32Array(n);
  let o = 0; for (const p of parts) { audio.set(p, o); o += p.length; }
  return audio;
}

self.onmessage = async (e) => {
  const m = e.data;
  try {
    if (m.type === "load") {
      ort = ort || await loadOrt(m.base);
      config = await (await fetch(new URL(m.config, m.base))).json();
      config.wf_lang = config.wf_lang || m.lang;
      session = await ort.InferenceSession.create(new URL(m.model, m.base).href, { executionProviders: ["wasm"] });
      self.postMessage({ type: "loaded", lang: m.lang, sampleRate: config.audio?.sample_rate || 22050, check: verifyVoice(config) });
    } else if (m.type === "say") {
      const t0 = performance.now(), audio = await synth(m.text);
      self.postMessage({ type: "audio", id: m.id, audio, ms: performance.now() - t0 }, [audio.buffer]);
    }
  } catch (err) {
    self.postMessage({ type: "error", stage: m.type, id: m.id, message: String(err && err.message || err) });
  }
};
