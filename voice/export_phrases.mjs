#!/usr/bin/env node
// Write every phrase WayFarer can say, per language, for voice training and native-speaker review.
//   node voice/export_phrases.mjs            -> voice/data/<lang>/app_phrases.txt and voice/REVIEW_<lang>.md
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { PHRASES, LABELS, stairText, t } from "../web/js/phrases.js";
import { spellDigits } from "../web/js/piper.js";
import { phrase } from "../web/js/alerts.js";
import { MOVERS } from "../web/js/hazards.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const langs = process.argv.slice(2).length ? process.argv.slice(2) : ["yo", "ha", "ig", "en"];
for (const lang of langs) {
  const lines = new Set(), review = [];
  const SAMPLE = { room: ["204", "105", "B12", "317"], floor: ["1", "2", "3"], here: ["1"], seen: ["203", "206"], m: ["2", "4"],
    place: ["exit"], dist: [""], items: [""], text: ["Exit"], updown: [t("up", lang)], last: [""] };
  for (const [key, text] of Object.entries(PHRASES[lang])) {
    if (PHRASES[lang] === PHRASES.en && lang !== "en") continue;
    let variants = /\{(where|side)\}/.test(text) ? ["left", "centre", "right"].map((side) => stairText({ key, vars: { side } }, lang)) : [text];
    for (const [ph, vals] of Object.entries(SAMPLE))
      variants = variants.flatMap((v) => (v.includes(`{${ph}}`) ? vals.map((x) => v.replaceAll(`{${ph}}`, x)) : [v]));
    variants = variants.filter((v) => !/\{/.test(v)).map((v) => (lang === "en" ? v : spellDigits(v, lang)));
    variants.forEach((v) => lines.add(v));
    if (text !== PHRASES.en[key] || lang === "en") review.push(`| ${key} | ${PHRASES.en[key].replace(/\|/g, "/")} | ${text.replace(/\|/g, "/")} | |`);
  }
  for (const kind of Object.keys(LABELS[lang])) {
    if (kind === "_") continue;
    for (const side of ["left", "centre", "right"]) {
      lines.add(phrase({ kind, side }, lang));
      if (MOVERS.has(kind)) lines.add(phrase({ kind, side, approaching: true }, lang));
    }
    review.push(`| label: ${kind} | ${LABELS.en[kind] || kind} | ${LABELS[lang][kind]} | |`);
  }
  // Digits on their own, so room numbers come out clearly.
  for (let n = 0; n < 10; n++) lines.add(lang === "en" ? String(n) : spellDigits(String(n), lang));
  const dir = join(HERE, "data", lang);
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, "app_phrases.txt"), [...lines].join("\n") + "\n");
  if (lang !== "en") writeFileSync(join(HERE, `REVIEW_${lang}.md`),
    `# ${lang}: native-speaker review\n\nCheck meaning, tone marks and natural wording. Safety phrases (drop_, stairs_, guide_lost) first.\nWrite corrections in the last column, then update web/js/phrases_ng.js.\n\n| key | English | Draft | Correction |\n|---|---|---|---|\n${review.join("\n")}\n`);
  console.log(`${lang}: ${lines.size} phrases`);
}
