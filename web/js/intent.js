// Spoken or typed commands -> intents. Ported (shortened) from server/voice.py.
// Intents: go_to {room|floor|place}, find {target}, stop, resume, repeat, describe, read_signs, where, help, unknown.

const UNITS = { zero: 0, oh: 0, o: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9,
  ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19,
  zéro: 0, un: 1, une: 1, deux: 2, trois: 3, quatre: 4, cinq: 5, sept: 7, huit: 8, neuf: 9, dix: 10 };
const TENS = { twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90, vingt: 20, trente: 30, quarante: 40, cinquante: 50 };
const HUNDRED = new Set(["hundred", "cent", "cents"]);

const norm = (s) => (s || "").toLowerCase().normalize("NFC").replace(/[’]/g, "'").replace(/\s+/g, " ").trim();
const has = (t, ...ps) => ps.some((p) => new RegExp(`(^|[^\\p{L}])${p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}($|[^\\p{L}])`, "u").test(t));

// "room two oh four" -> "room 204"; "two hundred and four" -> "204". Runs of digits are joined.
export function wordsToDigits(text) {
  const toks = norm(text).match(/\d+\w*|[\p{L}'-]+|[^\s\p{L}\d]/gu) || [];
  const out = [];
  for (let i = 0; i < toks.length;) {
    const isNum = (x) => x in UNITS || x in TENS || HUNDRED.has(x);
    if (!isNum(toks[i]) || (["o", "un", "une"].includes(toks[i]) && !(i + 1 < toks.length && isNum(toks[i + 1])) && !(out.length && /\d$/.test(out[out.length - 1])))) { out.push(toks[i]); i++; continue; }
    const run = [];
    while (i < toks.length && (isNum(toks[i]) || (toks[i] === "and" && run.length && i + 1 < toks.length && isNum(toks[i + 1])))) { if (toks[i] !== "and") run.push(toks[i]); i++; }
    if (run.some((x) => HUNDRED.has(x))) {
      let cur = 0; for (const x of run) { if (HUNDRED.has(x)) cur = (cur || 1) * 100; else cur += TENS[x] ?? UNITS[x]; }
      out.push(String(cur));
    } else {
      let s = "", pend = null;
      for (const x of run) {
        if (x in TENS) { if (pend != null) s += pend; pend = TENS[x]; }
        else if (pend != null && UNITS[x] < 10) { s += pend + UNITS[x]; pend = null; }
        else { if (pend != null) { s += pend; pend = null; } s += UNITS[x]; }
      }
      if (pend != null) s += pend;
      out.push(s);
    }
  }
  return out.join(" ").replace(/(\d) (?=\d)/g, "$1");
}

const ROOM_WORDS = "(?:room|rm|office|lab|lecture theatre|lt|salle|bureau|sala|yàrá|yara|ɗaki|daki|ụlọ)";
export function parseRoom(text) {
  const t = wordsToDigits(text);
  let m = t.match(new RegExp(ROOM_WORDS + "\\s*(?:number|numéro|no\\.?|n°|#)?\\s*([a-z]{0,2}\\s?-?\\d+(?:[.\\-]\\d+)?[a-z]?)\\b", "u"));
  if (m) return m[1].replace(/[\s-]/g, "").toUpperCase();
  m = t.match(/\b(?:to|à|vers|find)\s+(?:the\s+)?([a-z]?\d{2,4}[a-z]?)\b/);
  return m ? m[1].toUpperCase() : null;
}
export function parseFloor(text) {
  const t = wordsToDigits(text);
  let m = t.match(/\b(?:floor|level|étage|niveau|piso|planta)\s*(-?\d+)\b/); if (m) return parseInt(m[1], 10);
  m = t.match(/\b(\d+)(?:st|nd|rd|th|e|ème|er)?\s*(?:floor|level|étage|niveau|piso)\b/); if (m) return parseInt(m[1], 10);
  const ord = { first: 1, second: 2, third: 3, fourth: 4, fifth: 5, premier: 1, deuxième: 2, troisième: 3 };
  for (const [w, n] of Object.entries(ord)) if (new RegExp(`\\b${w}\\s+(?:floor|level|étage)`).test(t)) return n;
  if (has(t, "ground floor", "rez-de-chaussée", "planta baja")) return 0;
  return null;
}

export const PLACES = {
  toilet: ["toilet", "toilets", "restroom", "bathroom", "washroom", "loo", "gents", "ladies", "toilettes", "baño"],
  exit: ["exit", "way out", "sortie", "salida"],
  lift: ["lift", "elevator", "ascenseur", "ascensor"],
  stairs: ["stairs", "staircase", "escalier", "escaleras"],
  reception: ["reception", "front desk", "accueil", "recepción"],
  entrance: ["entrance", "way in", "entrée", "entrada"],
};
// Things the "find" beeping guide can look for (detector classes or naming-model keys or sign words).
export const FINDABLE = {
  door: ["door", "doorway", "porte", "puerta", "ilẹ̀kùn", "ƙofa", "ọnụ ụzọ"],
  exit: ["exit", "way out", "sortie", "salida", "ìjáde"],
  chair: ["chair", "seat", "somewhere to sit", "chaise", "silla", "àga", "kujera", "oche"],
  stairs: ["stairs", "staircase", "steps", "escalier", "àtẹ̀gùn", "matakala", "steepụ"],
  lift: ["lift", "elevator", "ascenseur"],
  table: ["table", "desk", "tábìlì", "tebur"],
  dustbin: ["dustbin", "bin", "trash can", "rubbish bin", "waste bin", "poubelle"],
  person: ["person", "someone", "somebody", "people", "personne"],
  bench: ["bench", "banc"],
};

export function parseIntent(text) {
  let t = norm(text).replace(/^(?:hey |ok |okay )?(?:wayfarer|guide)[,!.]?\s*/, "");
  if (!t) return { intent: "unknown", text };
  const words = t.match(/[\p{L}\d'-]+/gu) || [];
  if ((words.length <= 3 && has(t, "stop", "cancel", "pause", "halt", "arrête", "para", "dúró", "tsaya", "kwụsị")) || has(t, "stop navigation", "stop guiding")) return { intent: "stop" };
  if (words.length <= 3 && has(t, "resume", "continue", "carry on", "reprends")) return { intent: "resume" };
  if (has(t, "repeat", "say again", "say that again", "what did you say", "répète", "repite") || ["what", "what?", "huh", "huh?"].includes(t)) return { intent: "repeat" };
  if (has(t, "where am i", "où suis-je", "dónde estoy")) return { intent: "where" };
  if (has(t, "help", "what can you do", "aide", "ayuda")) return { intent: "help" };
  if (has(t, "read the sign", "read signs", "read the signs", "what does the sign say", "what does it say", "read it", "lis le panneau", "lis les panneaux", "read")) return { intent: "read_signs" };

  const findVerb = has(t, "find", "look for", "search for", "where is the nearest", "where's the nearest", "point me to", "trouve", "cherche", "busca", "wá", "nemo", "chọta");
  const navVerb = has(t, "take me", "go to", "bring me", "guide me", "lead me", "navigate", "where is", "where's", "how do i get", "get me to", "i want to go", "i need to go", "emmène-moi", "amène-moi", "je veux aller", "llévame", "quiero ir");
  const room = parseRoom(t), floor = parseFloor(t);
  if (room && (navVerb || findVerb || words.length <= 3 || new RegExp(ROOM_WORDS, "u").test(t))) return { intent: "go_to", room, ...(floor != null ? { floor } : {}) };
  if (floor != null && (navVerb || findVerb)) return { intent: "go_to", floor };
  if (findVerb) for (const [target, keys] of Object.entries(FINDABLE)) if (has(t, ...keys)) return { intent: "find", target };
  if (navVerb) for (const [place, keys] of Object.entries(PLACES)) if (has(t, ...keys)) return { intent: "go_to", place };
  if (has(t, "what's in front", "what is in front", "in front of me", "what do you see", "what can you see", "describe", "look around", "what's ahead", "what is ahead", "qu'y a-t-il devant", "qué hay delante")) return { intent: "describe" };
  return { intent: "unknown", text: text.trim() };
}
