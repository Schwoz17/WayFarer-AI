// Tests for WayFarer's own voices (Piper text -> ids) and the Nigerian-language phrases.
import test from "node:test";
import assert from "node:assert/strict";
import { textToPhonemes, phonemesToIds, textToIds, verifyVoice, sentences } from "../js/piper.js";
import { PHRASES, LABELS, LANGS, OWN_VOICE_LANGS, stairText, CORE_KEYS, NAV_SAFETY_KEYS } from "../js/phrases.js";
import { phrase } from "../js/alerts.js";

const idMap = { _: [0], "^": [1], $: [2], " ": [3], a: [4], b: [5], "\u0301": [6], "\u0323": [7], o: [8] };
const config = { phoneme_id_map: idMap, phoneme_map: {} };

test("piper: NFD splits Yoruba tone marks into their own symbols", () => {
  assert.deepEqual(textToPhonemes("Ó", config), ["o", "\u0301"]);
  assert.deepEqual(textToPhonemes("ọ́", config), ["o", "\u0323", "\u0301"]);
});
test("piper: BOS, PAD after every symbol, EOS; unknown symbols skipped", () => {
  assert.deepEqual(phonemesToIds(["a", "?", "b"], idMap), [1, 0, 4, 0, 5, 0, 2]);
  assert.deepEqual(textToIds("ab", config), [1, 0, 4, 0, 5, 0, 2]);
});
test("piper: training test vectors are checked on load", () => {
  const good = { ...config, wf_tests: [{ text: "ab", ids: [1, 0, 4, 0, 5, 0, 2] }] };
  assert.deepEqual(verifyVoice(good), { ok: true, checked: 1, failed: [] });
  const bad = { ...config, wf_tests: [{ text: "ab", ids: [1, 4, 5, 2] }] };
  assert.equal(verifyVoice(bad).ok, false);
});
test("piper: long text is split into sentences", () => {
  assert.deepEqual(sentences("Dúró. Fi ọ̀pá rẹ ṣàyẹ̀wò! Ok?"), ["Dúró.", "Fi ọ̀pá rẹ ṣàyẹ̀wò!", "Ok?"]);
});
test("Nigerian languages: listed, beta, own-voice, complete", () => {
  for (const l of ["yo", "ha", "ig"]) {
    assert.ok(LANGS[l].includes("beta")); assert.ok(OWN_VOICE_LANGS.has(l));
    for (const k of [...CORE_KEYS, ...NAV_SAFETY_KEYS]) assert.ok(PHRASES[l][k], `${l}.${k}`);
    for (const k of Object.keys(LABELS.en)) assert.ok(LABELS[l][k], `${l} label ${k}`);
  }
});
test("Nigerian languages: alerts and stair guidance read correctly", () => {
  assert.equal(phrase({ kind: "person", side: "left", approaching: true }, "yo"), "Ènìyàn ń bọ̀, lọ́wọ́ òsì");
  assert.equal(phrase({ kind: "dustbin", side: "centre" }, "ha"), "Kwandon shara a gaba");
  assert.equal(stairText({ key: "stairs_up_seen", vars: { side: "right" } }, "ig"), "Steepụ na-arịgo, n'aka nri gị. Jiri nwayọọ jee.");
  assert.ok(!/\{|\}/.test(stairText({ key: "stairs_turn", vars: { side: "left" } }, "yo")));
});
