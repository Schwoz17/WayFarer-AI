#!/usr/bin/env node
// Fetch the on-phone runtimes and models into web/vendor and web/models (needs internet once).
// Used by the GitHub Pages workflow; you can also run it locally:  node scripts/fetch_web_assets.mjs
//
//   web/vendor/mediapipe/   MediaPipe Tasks Vision (Apache-2.0) + wasm
//   web/vendor/transformers/ Transformers.js (Apache-2.0)
//   web/vendor/ort/         ONNX Runtime Web wasm files (MIT)
//   web/models/efficientdet_lite0.tflite          object detector (Apache-2.0)
//   web/models/depth-anything-v2-small/...        depth model (Apache-2.0)
//   web/models/mobileclip_s0/...                  naming model, image side only (Apple AMLR licence)
//   web/models/vocab_embeds.json                  naming vocabulary as text vectors
import { execSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, writeFileSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const WEB = join(ROOT, "web");
const VENDOR = join(WEB, "vendor"), MODELS = join(WEB, "models");
const skipDepth = process.argv.includes("--no-depth");

function sh(cmd, cwd) { console.log("$", cmd); execSync(cmd, { cwd, stdio: "inherit" }); }

async function download(urls, dest) {
  if (existsSync(dest) && statSync(dest).size > 0) { console.log("have", dest); return; }
  mkdirSync(dirname(dest), { recursive: true });
  for (const url of [].concat(urls)) {
    try {
      const r = await fetch(url);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const buf = Buffer.from(await r.arrayBuffer());
      writeFileSync(dest, buf);
      console.log(`got ${dest} (${(buf.length / 1e6).toFixed(1)} MB) from ${url}`);
      return;
    } catch (e) { console.warn(`  failed ${url}: ${e.message}`); }
  }
  throw new Error(`could not download ${dest}`);
}

// 1. JavaScript runtimes from npm
const tmp = mkdtempSync(join(tmpdir(), "wf-assets-"));
writeFileSync(join(tmp, "package.json"), JSON.stringify({ name: "wf-assets", private: true }));
sh("npm install --no-audit --no-fund @mediapipe/tasks-vision@^0.10 @huggingface/transformers@^3", tmp);
const nm = join(tmp, "node_modules");

const mp = join(nm, "@mediapipe", "tasks-vision");
mkdirSync(join(VENDOR, "mediapipe"), { recursive: true });
cpSync(join(mp, "vision_bundle.mjs"), join(VENDOR, "mediapipe", "vision_bundle.mjs"));
cpSync(join(mp, "wasm"), join(VENDOR, "mediapipe", "wasm"), { recursive: true });

if (!skipDepth) {
  const tdist = join(nm, "@huggingface", "transformers", "dist");
  const pick = ["transformers.web.min.js", "transformers.min.mjs", "transformers.min.js", "transformers.web.js", "transformers.mjs"]
    .find((f) => existsSync(join(tdist, f)));
  if (!pick) throw new Error("no Transformers.js browser bundle found in " + tdist);
  mkdirSync(join(VENDOR, "transformers"), { recursive: true });
  cpSync(join(tdist, pick), join(VENDOR, "transformers", "transformers.min.js"));
  // ONNX Runtime Web wasm files (whichever version Transformers.js depends on)
  const ortDirs = [join(nm, "onnxruntime-web", "dist"), join(nm, "@huggingface", "transformers", "node_modules", "onnxruntime-web", "dist")];
  const ortDist = ortDirs.find(existsSync);
  if (!ortDist) throw new Error("onnxruntime-web not found");
  mkdirSync(join(VENDOR, "ort"), { recursive: true });
  // wasm binaries + the ESM entry points (the voice worker uses ONNX Runtime directly)
  for (const f of readdirSync(ortDist)) if (/^ort(-wasm.*\.(wasm|mjs)|\.(wasm|all|webgpu)?\.?min\.mjs)$/.test(f)) cpSync(join(ortDist, f), join(VENDOR, "ort", f));
}

// 2. Models
// Text reading: PP-OCRv4 mobile (Apache-2.0), ONNX conversions hosted on Hugging Face.
await download([
  "https://huggingface.co/SWHL/RapidOCR/resolve/main/PP-OCRv4/ch_PP-OCRv4_det_infer.onnx",
  "https://huggingface.co/xberg-io/paddleocr-onnx-models/resolve/main/ch_PP-OCRv4_det_infer.onnx",
], join(MODELS, "ocr", "det.onnx"));
await download([
  "https://huggingface.co/breezedeus/cnocr-ppocr-en_PP-OCRv4/resolve/main/en_PP-OCRv4_rec_infer.onnx",
  "https://huggingface.co/xberg-io/paddleocr-onnx-models/resolve/main/en_PP-OCRv4_rec_infer.onnx",
  "https://huggingface.co/pitapo/rapidocr/resolve/main/onnx/PP-OCRv4/rec/en_PP-OCRv4_rec_infer.onnx",
], join(MODELS, "ocr", "rec_en.onnx"));
await download([
  "https://raw.githubusercontent.com/PaddlePaddle/PaddleOCR/release/2.7/ppocr/utils/en_dict.txt",
  "https://raw.githubusercontent.com/PaddlePaddle/PaddleOCR/main/ppocr/utils/en_dict.txt",
], join(MODELS, "ocr", "en_dict.txt"));

await download([
  "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/latest/efficientdet_lite0.tflite",
  "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/1/efficientdet_lite0.tflite",
  "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite",
], join(MODELS, "efficientdet_lite0.tflite"));

if (!skipDepth) {
  const hf = "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/";
  const dd = join(MODELS, "depth-anything-v2-small");
  for (const f of ["config.json", "preprocessor_config.json", "onnx/model_quantized.onnx", "onnx/model_q4f16.onnx"]) {
    await download(hf + f, join(dd, f));
  }
}
if (!skipDepth) {
  // Naming model: MobileCLIP-S0, image encoder only (fp16, about 23 MB).
  const hf = "https://huggingface.co/Xenova/mobileclip_s0/resolve/main/";
  const cd = join(MODELS, "mobileclip_s0");
  for (const f of ["config.json", "preprocessor_config.json", "onnx/vision_model_fp16.onnx", "onnx/vision_model_quantized.onnx"]) {
    await download(hf + f, join(cd, f));
  }
  // Text side: computed once here, saved as vectors.
  cpSync(join(ROOT, "scripts", "build_vocab.mjs"), join(tmp, "build_vocab.mjs"));
  execSync("node build_vocab.mjs", { cwd: tmp, stdio: "inherit", env: { ...process.env, WF_ROOT: ROOT } });
}
// Nigerian voices (trained with voice/, hosted e.g. on Hugging Face): voices/sources.json
//   {"yo": {"name": "...", "licence": "...", "model_url": "https://.../model.onnx", "config_url": "https://.../model.onnx.json"}}
const srcPath = join(WEB, "voices", "sources.json");
if (existsSync(srcPath)) {
  const sources = JSON.parse(readFileSync(srcPath, "utf8")), manifest = {};
  for (const [lang, v] of Object.entries(sources)) {
    try {
      await download(v.model_url, join(WEB, "voices", lang, "model.onnx"));
      await download(v.config_url, join(WEB, "voices", lang, "model.onnx.json"));
      manifest[lang] = { name: v.name, licence: v.licence, model: `voices/${lang}/model.onnx`, config: `voices/${lang}/model.onnx.json` };
    } catch (e) { console.warn(`voice ${lang} skipped: ${e.message}`); }
  }
  writeFileSync(join(WEB, "voices", "manifest.json"), JSON.stringify(manifest, null, 2));
}
console.log("done: web/vendor and web/models are ready");
