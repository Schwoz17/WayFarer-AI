#!/usr/bin/env node
// Turn the naming vocabulary (web/js/vocab.js) into text vectors once, at build time, so the
// phone only needs the small image model. Writes web/models/vocab_embeds.json.
// Needs internet the first time (downloads the MobileCLIP-S0 text model into a cache).
// Run by scripts/fetch_web_assets.mjs, which copies it next to a node_modules that has
// @huggingface/transformers and sets WF_ROOT to the repo root.
import { writeFileSync, mkdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = process.env.WF_ROOT || resolve(dirname(fileURLToPath(import.meta.url)), "..");
const MODEL = process.env.WF_CLIP_MODEL || "Xenova/mobileclip_s0";

const tf = await import("@huggingface/transformers");
const { promptList } = await import(pathToFileURL(join(ROOT, "web", "js", "vocab.js")).href);

const prompts = promptList();
const tokenizer = await tf.AutoTokenizer.from_pretrained(MODEL);
const textModel = await tf.CLIPTextModelWithProjection.from_pretrained(MODEL, { dtype: "fp32" });
const inputs = tokenizer(prompts.map((p) => p.text), { padding: "max_length", truncation: true });
const { text_embeds } = await textModel(inputs);
const norm = text_embeds.normalize(2, -1);
const [n, dim] = norm.dims;
const data = Array.from(norm.data, (x) => Math.round(x * 1e5) / 1e5);
const out = { model: MODEL, dim, keys: prompts.map((p) => p.key), texts: prompts.map((p) => p.text), data };
const dest = join(ROOT, "web", "models", "vocab_embeds.json");
mkdirSync(dirname(dest), { recursive: true });
writeFileSync(dest, JSON.stringify(out));
console.log(`wrote ${dest}: ${n} prompts x ${dim}`);
