// Piper voice helpers (pure). WayFarer's Nigerian voices are Piper models trained with
// phoneme_type "text": the model reads characters (Unicode code points after NFD, so Yoruba tone
// marks are their own symbols). This must match training exactly; voice/ writes test vectors
// (text -> ids from the training data) into model.onnx.json as "wf_tests", checked on load.

export const BOS = "^", EOS = "$", PAD = "_";

export function textToPhonemes(text, config) {
  const casing = config?.wf_casing || "lower";
  let s = (text || "").normalize("NFD");
  if (casing === "lower") s = s.toLowerCase();
  // Piper's phoneme map can turn one symbol into several (e.g. remove quotes).
  const map = config?.phoneme_map || {};
  const out = [];
  for (const ch of s) out.push(...(map[ch] || [ch]));
  return out;
}

// Same scheme as piper-phonemize: BOS, PAD, then each known phoneme followed by PAD, then EOS.
export function phonemesToIds(phonemes, idMap) {
  const ids = [...(idMap[BOS] || []), ...(idMap[PAD] || [])];
  for (const p of phonemes) {
    if (!(p in idMap)) continue;                // unknown symbols are skipped, like Piper
    ids.push(...idMap[p], ...idMap[PAD]);
  }
  ids.push(...(idMap[EOS] || []));
  return ids;
}

export function textToIds(text, config) {
  return phonemesToIds(textToPhonemes(text, config), config.phoneme_id_map);
}

// Check the training test vectors, if the voice has them. Returns {ok, checked, failed: [...]}.
export function verifyVoice(config) {
  const tests = config?.wf_tests || [];
  const failed = [];
  for (const tcase of tests) {
    const got = textToIds(tcase.text, config);
    if (got.join(",") !== tcase.ids.join(",")) failed.push(tcase.text);
  }
  return { ok: failed.length === 0, checked: tests.length, failed };
}

// Split long text into sentences: shorter inputs synthesise faster and start sooner.
export function sentences(text) {
  return (text || "").split(/(?<=[.!?])\s+/).map((x) => x.trim()).filter(Boolean);
}

// Character voices cannot read digits: spell them out, one by one ("204" -> "two zero four"),
// which is also how room numbers are read aloud.
export const DIGIT_WORDS = {
  en: ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"],
  yo: ["òdo", "ọ̀kan", "méjì", "mẹ́ta", "mẹ́rin", "márùn-ún", "mẹ́fà", "méje", "mẹ́jọ", "mẹ́sàn-án"],
  ha: ["sifili", "ɗaya", "biyu", "uku", "huɗu", "biyar", "shida", "bakwai", "takwas", "tara"],
  ig: ["efu", "otu", "abụọ", "atọ", "anọ", "ise", "isii", "asaa", "asatọ", "itoolu"],
};
export function spellDigits(text, lang = "en") {
  const words = DIGIT_WORDS[lang] || DIGIT_WORDS.en;
  return (text || "").replace(/\d+/g, (num) => " " + [...num].map((d) => words[+d]).join(" ") + " ").replace(/\s+([,.!?])/g, "$1").replace(/\s+/g, " ").trim();
}
