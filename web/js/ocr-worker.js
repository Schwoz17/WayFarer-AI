// Text reading worker: PP-OCRv4 mobile (Apache-2.0) with ONNX Runtime Web, off the main thread.
//   detector: ch_PP-OCRv4_det (language-agnostic, ~4.8 MB) -> text boxes (DB post-processing)
//   reader:   en_PP-OCRv4_rec (~7.7 MB, Latin letters, digits, punctuation) -> text per box (CTC)
// In:  {type:"load", base}  {type:"read", id, bitmap, maxSide}
// Out: {type:"loaded"} {type:"text", id, items: [{text, box, conf}], w, h, ms} {type:"error"}
import { dbBoxes, ctcDecode } from "./ocr.js";

let ort = null, det = null, rec = null, dict = null;

async function loadOrt(base) {
  for (const f of ["ort.wasm.min.mjs", "ort.min.mjs", "ort.all.min.mjs"]) {
    try { const m = await import(new URL(`vendor/ort/${f}`, base).href); const o = m.default || m; o.env.wasm.wasmPaths = new URL("vendor/ort/", base).href; return o; } catch (_) {}
  }
  throw new Error("ONNX Runtime Web not found");
}

// BGR, ImageNet mean/std (PaddleOCR detector preprocessing)
function detTensor(img, w, h) {
  const d = img.data, n = w * h, out = new Float32Array(3 * n);
  const mean = [0.485, 0.456, 0.406], std = [0.229, 0.224, 0.225];
  for (let i = 0; i < n; i++) {
    const r = d[4 * i] / 255, g = d[4 * i + 1] / 255, b = d[4 * i + 2] / 255;
    out[i] = (b - mean[0]) / std[0]; out[n + i] = (g - mean[1]) / std[1]; out[2 * n + i] = (r - mean[2]) / std[2];
  }
  return new ort.Tensor("float32", out, [1, 3, h, w]);
}

// Reader input: height 48, keep aspect ratio, (x/255 - 0.5)/0.5, BGR
function recTensor(canvas, box) {
  const [x1, y1, x2, y2] = box, bw = Math.max(1, x2 - x1), bh = Math.max(1, y2 - y1);
  const H = 48, W = Math.max(16, Math.min(640, Math.ceil((bw / bh) * H / 8) * 8));
  const c = new OffscreenCanvas(W, H), g = c.getContext("2d");
  g.drawImage(canvas, x1, y1, bw, bh, 0, 0, W, H);
  const d = g.getImageData(0, 0, W, H).data, n = W * H, out = new Float32Array(3 * n);
  for (let i = 0; i < n; i++) {
    out[i] = (d[4 * i + 2] / 255 - 0.5) / 0.5; out[n + i] = (d[4 * i + 1] / 255 - 0.5) / 0.5; out[2 * n + i] = (d[4 * i] / 255 - 0.5) / 0.5;
  }
  return new ort.Tensor("float32", out, [1, 3, H, W]);
}

self.onmessage = async (e) => {
  const m = e.data;
  try {
    if (m.type === "load") {
      ort = await loadOrt(m.base);
      const opts = { executionProviders: ["wasm"], graphOptimizationLevel: "all" };
      det = await ort.InferenceSession.create(new URL("models/ocr/det.onnx", m.base).href, opts);
      rec = await ort.InferenceSession.create(new URL("models/ocr/rec_en.onnx", m.base).href, opts);
      const txt = await (await fetch(new URL("models/ocr/en_dict.txt", m.base))).text();
      dict = txt.split(/\r?\n/); if (dict[dict.length - 1] === "") dict.pop();
      dict.push(" ");                                   // use_space_char
      self.postMessage({ type: "loaded", chars: dict.length });
    } else if (m.type === "read") {
      const t0 = performance.now(), bmp = m.bitmap;
      // Detector input: long side <= maxSide, both sides multiples of 32.
      const s = Math.min(1, (m.maxSide || 736) / Math.max(bmp.width, bmp.height));
      const W = Math.max(32, Math.round((bmp.width * s) / 32) * 32), H = Math.max(32, Math.round((bmp.height * s) / 32) * 32);
      const full = new OffscreenCanvas(bmp.width, bmp.height); full.getContext("2d").drawImage(bmp, 0, 0); bmp.close();
      const small = new OffscreenCanvas(W, H), sg = small.getContext("2d"); sg.drawImage(full, 0, 0, W, H);
      const out = await det.run({ [det.inputNames[0]]: detTensor(sg.getImageData(0, 0, W, H), W, H) });
      const prob = out[det.outputNames[0]];
      const boxes = dbBoxes(prob.data, W, H).map((b) => ({
        box: [b.box[0] * full.width / W, b.box[1] * full.height / H, b.box[2] * full.width / W, b.box[3] * full.height / H], score: b.score,
      })).slice(0, m.maxBoxes || 24);
      const items = [];
      for (const b of boxes) {
        const r = await rec.run({ [rec.inputNames[0]]: recTensor(full, b.box) });
        const logits = r[rec.outputNames[0]];
        const [, T, C] = logits.dims;
        const { text, conf } = ctcDecode(logits.data, T, C, dict);
        if (text.trim()) items.push({ text: text.trim(), box: b.box, conf: conf * Math.min(1, b.score + 0.2) });
      }
      self.postMessage({ type: "text", id: m.id, items, w: full.width, h: full.height, ms: performance.now() - t0 });
    }
  } catch (err) {
    self.postMessage({ type: "error", stage: m.type, id: m.id, message: String(err && err.message || err) });
  }
};
