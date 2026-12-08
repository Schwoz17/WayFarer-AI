"""Voice layer: speech to text (faster-whisper), intent parser, optional Piper TTS.

Speech output is the phone's speechSynthesis by default; Piper is optional
(set PIPER_VOICE to a .onnx voice file). Barge-in: tapping the talk button on
the phone cancels any speech in progress; alerts interrupt everything.

The intent parser is pure logic and unit-tested. It understands English and
French (plus a few Spanish words) and spoken numbers ("room two oh four").
"""
from __future__ import annotations

import io
import re
import unicodedata
import wave

import numpy as np

from . import config

# --------------------------------------------------------------------------
# Spoken numbers -> digits
# --------------------------------------------------------------------------
_UNITS = {"zero": 0, "oh": 0, "o": 0, "nought": 0, "one": 1, "two": 2, "three": 3, "four": 4,
          "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
          "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
          "seventeen": 17, "eighteen": 18, "nineteen": 19,
          # French
          "zéro": 0, "zero_fr": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5,
          "six_fr": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90, "vingt": 20, "trente": 30, "quarante": 40, "cinquante": 50}
_HUNDRED = {"hundred", "cent", "cents"}
_ORDINAL_FLOOR = {"ground": 0, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
                  "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
                  "premier": 1, "première": 1, "deuxième": 2, "second_fr": 2, "troisième": 3,
                  "quatrième": 4, "cinquième": 5, "rez-de-chaussée": 0}


def words_to_digits(text: str) -> str:
    """Turn spoken number words into digits, leaving other words alone.

    "room two oh four" -> "room 204";  "two hundred and four" -> "204";
    "room twenty one" -> "room 21";    "deux cent quatre" -> "204".
    Runs of single digits are concatenated (how people read room numbers).
    """
    tokens = re.findall(r"\d+(?:[.,]\d+)*\w*|[\w'-]+|[^\w\s]", text.lower())
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in _UNITS or tok in _TENS or (tok in _HUNDRED and i + 1 < len(tokens)):
            # consume a run of number words
            run = []
            while i < len(tokens) and (tokens[i] in _UNITS or tokens[i] in _TENS or tokens[i] in _HUNDRED
                                       or (tokens[i] == "and" and run and i + 1 < len(tokens)
                                           and (tokens[i + 1] in _UNITS or tokens[i + 1] in _TENS))):
                run.append(tokens[i])
                i += 1
            # Lone "o"/"un"/"une" that are probably words, not numbers.
            if run in (["o"], ["un"], ["une"]):
                out.append(run[0])
                continue
            out.append(_run_to_number(run))
            continue
        out.append(tok)
        i += 1
    s = " ".join(out)
    return re.sub(r"\s+([^\w\s])", r"\1", s)


def _run_to_number(run: list[str]) -> str:
    run = [t for t in run if t != "and"]
    if any(t in _HUNDRED for t in run):          # "two hundred and four" -> arithmetic
        cur = 0
        for t in run:
            if t in _HUNDRED:
                cur = (cur or 1) * 100
            elif t in _TENS:
                cur += _TENS[t]
            else:
                cur += _UNITS[t]
        return str(cur)
    # Otherwise read groups left to right, the way room numbers are spoken:
    # "two oh four" -> 204, "one twenty" -> 120, "twenty one" -> 21.
    out, i = "", 0
    while i < len(run):
        tok = run[i]
        if tok in _TENS:
            val = _TENS[tok]
            if i + 1 < len(run) and run[i + 1] in _UNITS and 0 < _UNITS[run[i + 1]] < 10:
                val += _UNITS[run[i + 1]]
                i += 1
            out += str(val)
        else:
            out += str(_UNITS[tok])
        i += 1
    return out


# --------------------------------------------------------------------------
# Intent parser
# --------------------------------------------------------------------------
ROOM_WORDS = r"(?:room|rm|salle|office|bureau|lab|laboratory|laboratoire|classroom|lecture theatre|lt|sala|aula|raum|zimmer|habitaci[oó]n|chambre|غرفة|قاعة)"
PLACES = {
    "toilet": ["toilet", "toilets", "restroom", "bathroom", "washroom", "loo", "wc", "toilettes", "baño", "aseo"],
    "exit": ["exit", "way out", "sortie", "salida", "ausgang"],
    "lift": ["lift", "elevator", "ascenseur", "ascensor", "aufzug"],
    "stairs": ["stairs", "staircase", "stairway", "escalier", "escaliers", "escalera", "escaleras", "treppe"],
    "reception": ["reception", "front desk", "information desk", "accueil", "recepción", "empfang"],
    "entrance": ["entrance", "main door", "front door", "entrée", "entrada", "eingang"],
}
LANG_NAMES = {"english": "en", "anglais": "en", "french": "fr", "français": "fr", "francais": "fr",
              "spanish": "es", "español": "es", "portuguese": "pt", "german": "de", "arabic": "ar",
              "yoruba": "yo", "hausa": "ha", "igbo": "ig", "swahili": "sw", "chinese": "zh", "japanese": "ja"}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower().strip()
    text = text.replace("’", "'")
    return re.sub(r"\s+", " ", text)


def _has(text: str, *phrases: str) -> bool:
    return any(re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", text) for p in phrases)


def parse_room(text: str) -> str | None:
    """Find a room label like 204, B12, 2.04 or LT1 in an utterance (spoken numbers allowed)."""
    t = words_to_digits(_norm(text))
    m = re.search(ROOM_WORDS + r"\s*(?:number|numéro|no\.?|n°|#)?\s*([a-z]{0,2}\s?-?\d+(?:[.\-]\d+)?[a-z]?)\b", t)
    if m:
        return re.sub(r"[\s-]", "", m.group(1)).upper()
    m = re.search(r"\b(?:to|à|a|vers|go to|find)\s+(?:the\s+)?([a-z]?\d{2,4}[a-z]?)\b", t)
    if m:
        return m.group(1).upper()
    return None


def parse_floor(text: str) -> int | None:
    t = words_to_digits(_norm(text))
    m = re.search(r"\b(?:floor|level|étage|niveau|piso|planta|etage)\s*(-?\d+)\b", t)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(\d+)(?:st|nd|rd|th|e|ème|er)?\s*(?:floor|level|étage|niveau|piso)\b", t)
    if m:
        return int(m.group(1))
    for word, n in _ORDINAL_FLOOR.items():
        if re.search(r"\b" + re.escape(word.split("_")[0]) + r"\s+(?:floor|level|étage)\b", t):
            return n
    if _has(t, "ground floor", "rez-de-chaussée", "rez de chaussée", "planta baja"):
        return 0
    return None


_QUERY_RE = re.compile(
    r"(?:take me|bring me|guide me|lead me|get me|walk me|navigate|directions|how do i get|i want to go|i need to go"
    r"|go|emm[eè]ne[- ]moi|am[eè]ne[- ]moi|conduis[- ]moi|guide[- ]moi|je veux aller|aller|ll[eé]vame|quiero ir"
    r"|where is|where's|where are|o[uù] est|o[uù] sont|d[oó]nde est[aá]|find)"
    r"\s+(?:(?:to|towards|à|a|au|aux|vers|hasta|al)\s+)?(?:(?:the|la|le|les|el)\s+|l')?(.+?)[\s?.!]*$")
_ROOM_IN_RE = re.compile(r"\d\w*\s+(?:in|at|inside|of|dans|à|au|en)\s+(?:(?:the|la|le|el)\s+|l')?(.+?)[\s?.!]*$")
_NOT_A_PLACE = re.compile(r"^(?:floor|level|étage|this|here|there|ici|the building|le bâtiment|it|me)\b")
_CHOICES = {"one": 1, "first": 1, "1": 1, "un": 1, "une": 1, "premier": 1, "première": 1, "uno": 1, "primero": 1,
            "two": 2, "second": 2, "2": 2, "deux": 2, "deuxième": 2, "dos": 2, "segundo": 2,
            "three": 3, "third": 3, "3": 3, "trois": 3, "troisième": 3, "tres": 3, "tercero": 3}


def place_query(text: str) -> str | None:
    """The destination words after 'take me to', 'go to', 'emmène-moi à' ...: a place name to
    look up on the offline map, e.g. 'take me to the Main Library' -> 'main library'."""
    t = _norm(text)
    m = _QUERY_RE.search(t)
    if not m:
        return None
    q = m.group(1).strip(" ,.;:!?")
    q = re.sub(r"^(?:please|s'il te plaît|s'il vous plaît)\s+|\s+(?:please|s'il te plaît|s'il vous plaît)$", "", q)
    if not q or _NOT_A_PLACE.match(q) or len(q) > 80:
        return None
    return q


def parse_choice(text: str) -> int | None:
    """'one' / 'the first one' / 'number 2' / 'deuxième' -> 1..3, else None."""
    words = re.findall(r"[\w'-]+", _norm(text))
    if not words or len(words) > 5:
        return None
    for w in words:
        if w in _CHOICES:
            return _CHOICES[w]
    return None


def parse_intent(text: str) -> dict:
    """Map an utterance to {"intent": ..., ...}.

    Intents: stop, resume, go_back, go_to (room/floor/place/query), read_signs, describe, list_maps,
    where, repeat, set_lang, save_route, help, ask (free question), unknown.
    """
    t = _norm(text)
    t = re.sub(r"^(?:hey |ok |okay )?(?:wayfarer|guide)[,!.]?\s*", "", t)
    if not t:
        return {"intent": "unknown", "text": text}
    words = re.findall(r"[\w'-]+", t)

    if (len(words) <= 3 and _has(t, "stop", "cancel", "pause", "halt", "arrête", "arrêter", "stop guiding",
                                   "para", "detente", "annule")) or _has(t, "stop navigation", "cancel navigation"):
        return {"intent": "stop"}
    if len(words) <= 3 and _has(t, "resume", "continue", "carry on", "go on", "reprends", "continue"):
        return {"intent": "resume"}
    if len(words) <= 4 and _has(t, "skip", "next landmark", "found it", "got it", "passed it", "suivant",
                                 "passe", "trouvé"):
        return {"intent": "skip"}
    if _has(t, "take me back", "go back", "back the way", "way we came", "way i came", "return to the start",
            "back to the start", "back to where", "retrace", "ramène-moi", "ramene-moi", "ramène moi",
            "retour", "revenir", "llévame de vuelta", "volver"):
        return {"intent": "go_back"}
    if _has(t, "save this route", "save the route", "remember this route", "enregistre"):
        return {"intent": "save_route"}
    m = re.search(r"\b(?:speak|talk|switch to|use|parle|parlez|en)\s+(\w+)\b", t)
    if m and m.group(1) in LANG_NAMES and len(words) <= 5:
        return {"intent": "set_lang", "lang": LANG_NAMES[m.group(1)]}

    m = re.search(r"\b(?:i'?m|i am|we'?re|we are|je suis|nous sommes|on est|estoy|estamos)\s+(?:now\s+)?"
                  r"(?:on|at|in|au|à|a|en)\b", t)
    if m and parse_floor(t) is not None:
        return {"intent": "set_floor", "floor": parse_floor(t)}

    nav = _has(t, "take me", "go to", "bring me", "guide me", "lead me", "find", "navigate", "where is",
               "where's", "where are", "où sont", "ou sont", "how do i get", "get me", "i need", "i want to go", "emmène-moi", "emmene-moi",
               "amène-moi", "conduis-moi", "je veux aller", "aller à", "où est", "ou est", "llévame",
               "dónde está", "quiero ir")
    room = parse_room(t)
    floor = parse_floor(t)
    if room and (nav or len(words) <= 3 or re.search(ROOM_WORDS, t)):
        r = {"intent": "go_to", "room": room}
        if floor is not None:
            r["floor"] = floor
        m = _ROOM_IN_RE.search(t)       # "room 204 in the Faculty of Engineering"
        if m and not _NOT_A_PLACE.match(m.group(1)) and parse_floor(m.group(1)) is None:
            r["query"] = m.group(1).strip()
        return r
    if floor is not None and nav:
        return {"intent": "go_to", "floor": floor}
    if _has(t, "list maps", "list the maps", "which maps", "what maps", "offline maps", "list of maps",
            "quelles cartes", "liste des cartes", "cartes hors ligne"):
        return {"intent": "list_maps"}
    if nav:
        q = place_query(t)
        asked = bool(re.search(r"\b(?:where|o[uù]|d[oó]nde)\b", t))
        for place, keys in PLACES.items():
            if _has(t, *keys):
                r = {"intent": "go_to", "place": place}
                if q and len(q.split()) > 1:
                    r["query"] = q
                return r
        if q:
            r = {"intent": "go_to", "query": q}
            if asked:
                r["question"] = text.strip()     # "where is my bag?" may not be a place at all
            return r

    if _has(t, "read the sign", "read signs", "read the signs", "what does the sign say", "what do the signs say",
            "any signs", "read it", "what does it say", "lis le panneau", "lis les panneaux",
            "que dit le panneau", "lee el letrero", "read"):
        return {"intent": "read_signs"}
    if _has(t, "where am i", "où suis-je", "ou suis-je", "où je suis", "dónde estoy", "status"):
        return {"intent": "where"}
    if _has(t, "repeat", "say again", "say that again", "pardon", "sorry?", "what did you say", "répète",
            "repite") or t in ("what", "what?", "huh", "huh?"):
        return {"intent": "repeat"}
    if _has(t, "help", "what can you do", "aide", "ayuda"):
        return {"intent": "help"}
    if _has(t, "what's in front", "what is in front", "in front of me", "what do you see", "what can you see",
            "describe", "look around", "what's around", "what is around", "what's ahead", "what is ahead",
            "qu'est-ce qu'il y a devant", "qu'y a-t-il devant", "décris", "que vois-tu", "qué hay delante",
            "describe"):
        return {"intent": "describe"}
    if t.endswith("?") or re.match(r"^(is|are|can|could|do|does|did|what|where|who|which|how|why|when|"
                                   r"est-ce|y a-t-il|qui|quoi|où|combien|hay|qué|quién)\b", t):
        return {"intent": "ask", "question": text.strip()}
    return {"intent": "unknown", "text": text.strip()}


# --------------------------------------------------------------------------
# Audio helpers
# --------------------------------------------------------------------------
def wav_to_float32(wav: bytes) -> tuple[np.ndarray, int]:
    """Decode a PCM16 WAV into mono float32 in [-1, 1]."""
    with wave.open(io.BytesIO(wav), "rb") as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError("expected 16-bit PCM WAV")
    a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return a, rate


def resample(a: np.ndarray, src: int, dst: int = 16000) -> np.ndarray:
    if src == dst or a.size == 0:
        return a
    n = int(round(a.size * dst / src))
    return np.interp(np.linspace(0, a.size - 1, n), np.arange(a.size), a).astype(np.float32)


# --------------------------------------------------------------------------
# Speech to text
# --------------------------------------------------------------------------
class Transcriber:
    """faster-whisper (small) with language detect and Silero VAD filtering, lazily imported."""

    def __init__(self, model: str = config.WHISPER_MODEL):
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise config.missing_dep("faster-whisper") from e
        config.WHISPER_DIR.mkdir(parents=True, exist_ok=True)
        self.model = WhisperModel(model, device=config.WHISPER_DEVICE, compute_type=config.WHISPER_COMPUTE,
                                  download_root=str(config.WHISPER_DIR), local_files_only=config.OFFLINE)

    def __call__(self, wav: bytes) -> tuple[str, str, float]:
        audio, rate = wav_to_float32(wav)
        audio = resample(audio, rate, 16000)
        segments, info = self.model.transcribe(audio, beam_size=1, vad_filter=True,
                                               vad_parameters={"min_silence_duration_ms": 400})
        text = " ".join(s.text.strip() for s in segments).strip()
        return text, info.language, float(info.language_probability)


class FakeTranscriber:
    """DEMO_MODE: ignores the audio and returns canned phrases in order."""

    PHRASES = ["Take me to Room 204", "What's in front of me?", "Read the signs", "Take me back", "Stop"]

    def __init__(self):
        self.i = 0

    def __call__(self, wav: bytes) -> tuple[str, str, float]:
        text = self.PHRASES[self.i % len(self.PHRASES)]
        self.i += 1
        return text, "en", 1.0


# --------------------------------------------------------------------------
# Optional Piper TTS (server-side voice)
# --------------------------------------------------------------------------
class PiperTTS:
    def __init__(self, voice_path: str = config.PIPER_VOICE):
        try:
            from piper import PiperVoice
        except ImportError as e:
            raise config.missing_dep("piper-tts") from e
        self.voice = PiperVoice.load(voice_path)

    def __call__(self, text: str) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            if hasattr(self.voice, "synthesize_wav"):     # piper-tts >= 1.3
                self.voice.synthesize_wav(text, w)
            else:                                         # piper-tts 1.2
                self.voice.synthesize(text, w)
        return buf.getvalue()


if __name__ == "__main__":
    for s in ["Take me to Room 204", "take me to room two oh four", "Emmène-moi à la salle 312",
              "go to the second floor", "where are the toilets?", "What's in front of me?",
              "Is anyone at the desk?", "Take me back the way we came", "stop", "speak French",
              "read the sign", "room two hundred and four please"]:
        print(f"{s!r:45} -> {parse_intent(s)}")
