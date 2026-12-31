// Vision worker, off the main thread so hazard alerts never wait for it:
//   depth  - Depth Anything V2 Small (Apache-2.0): relative inverse depth, bigger = closer
//   naming - MobileCLIP-S0 image encoder + precomputed text vectors (vocab_embeds.json):
//            names what the detector cannot (dustbin, pole, gutter, stairs...)
// Messages in:  {type:"load", base, preferGpu, depthW, depthH}
//               {type:"frame", id, bitmap, depth:bool, crops:{name:[x0,y0,x1,y1]}|null}
// Messages out: {type:"loaded", depth, naming} | {type:"result", id, depth?, names?, ms} | {type:"error"}
import { classify } from "./vocab.js";

let tf = null, depthPipe = null, clip = null, vocab = null;

async function tryLoad(fn, tries) {
  let last;
  for (const o of tries) { try { return [await fn(o), o]; } catch (e) { last = e; } }
  throw last;
}

async function load(m) {
  tf = await import(new URL("vendor/transformers/transformers.min.js", m.base).href);
  tf.env.allowRemoteModels = false;
  tf.env.allowLocalModels = true;
  tf.env.localModelPath = new URL("models/", m.base).href;
  tf.env.backends.onnx.wasm.wasmPaths = new URL("vendor/ort/", m.base).href;
  const gpu = m.preferGpu && self.navigator.gpu;
  const status = { depth: "off", naming: "off" };

  try {
    const [p, o] = await tryLoad((o) => tf.pipeline("depth-estimation", "depth-anything-v2-small", o),
      gpu ? [{ device: "webgpu", dtype: "q4f16" }, { device: "wasm", dtype: "q8" }] : [{ device: "wasm", dtype: "q8" }]);
    depthPipe = p;
    try { const ip = p.processor.image_processor; ip.size = { width: m.depthW, height: m.depthH }; ip.keep_aspect_ratio = false; } catch (_) {}
    status.depth = `Depth Anything V2 Small (${o.device})`;
  } catch (e) { status.depthError = String(e && e.message || e); }

  try {
    const r = await fetch(new URL("models/vocab_embeds.json", m.base));
    if (!r.ok) throw new Error("vocab_embeds.json missing");
    const v = await r.json();
    vocab = { dim: v.dim, keys: v.keys, data: Float32Array.from(v.data) };
    const [model, o] = await tryLoad((o) => tf.CLIPVisionModelWithProjection.from_pretrained("mobileclip_s0", o),
      gpu ? [{ device: "webgpu", dtype: "fp16" }, { device: "wasm", dtype: "fp16" }, { device: "wasm", dtype: "q8" }]
          : [{ device: "wasm", dtype: "fp16" }, { device: "wasm", dtype: "q8" }]);
    const processor = await tf.AutoProcessor.from_pretrained("mobileclip_s0");
    clip = { model, processor };
    status.naming = `MobileCLIP-S0 (${o.device}), ${new Set(vocab.keys).size} names`;
  } catch (e) { status.namingError = String(e && e.message || e); }

  return status;
}

function rawFromCanvas(canvas) {
  const g = canvas.getContext("2d"), id = g.getImageData(0, 0, canvas.width, canvas.height);
  return new tf.RawImage(id.data, id.width, id.height, 4);
}

async function runDepth(canvas) {
  const out = await depthPipe(rawFromCanvas(canvas));
  const pd = out.predicted_depth, d = pd.dims;
  return { w: d[d.length - 1], h: d[d.length - 2], data: Float32Array.from(pd.data) };
}

async function runNames(canvas, crops) {
  const names = {}, entries = Object.entries(crops);
  const images = entries.map(([, [x0, y0, x1, y1]]) => {
    const w = Math.max(8, Math.round((x1 - x0) * canvas.width)), h = Math.max(8, Math.round((y1 - y0) * canvas.height));
    const c = new OffscreenCanvas(w, h);
    c.getContext("2d").drawImage(canvas, x0 * canvas.width, y0 * canvas.height, w, h, 0, 0, w, h);
    return rawFromCanvas(c);
  });
  const inputs = await clip.processor(images);
  const { image_embeds } = await clip.model(inputs);
  const dim = image_embeds.dims[1];
  entries.forEach(([name], i) => {
    const ranked = classify(image_embeds.data.slice(i * dim, (i + 1) * dim), vocab).slice(0, 3);
    names[name] = ranked;
  });
  return names;
}

self.onmessage = async (e) => {
  const m = e.data;
  try {
    if (m.type === "load") {
      self.postMessage({ type: "loaded", ...(await load(m)) });
    } else if (m.type === "frame") {
      const t0 = performance.now(), bmp = m.bitmap;
      const canvas = new OffscreenCanvas(bmp.width, bmp.height);
      canvas.getContext("2d").drawImage(bmp, 0, 0); bmp.close();
      const res = { type: "result", id: m.id };
      if (m.depth && depthPipe) { const t1 = performance.now(); res.depth = await runDepth(canvas); res.depthMs = performance.now() - t1; }
      if (m.crops && clip) { const t1 = performance.now(); res.names = await runNames(canvas, m.crops); res.namesMs = performance.now() - t1; }
      res.ms = performance.now() - t0;
      self.postMessage(res, res.depth ? [res.depth.data.buffer] : []);
    }
  } catch (err) {
    self.postMessage({ type: "error", stage: m.type, message: String(err && err.message || err) });
  }
};
