"""Slow loop (understanding): EasyOCR + a vision model through Ollama -> observation JSON.

Runs every ~2.5 s, or at once when the user asks something. Output:

    {"t": ..., "signs": [{"text", "lang", "meaning", "arrow", "side", "rooms": [lo, hi], "floor"}],
     "doors": [{"label": "204", "side": "right", "approx_m": 4}],
     "stairs": {"seen": bool, "side", "approx_m", "direction"},
     "lift": {"seen": bool, "side"}, "landmarks": [...], "answer": str | None, "source": "ocr" | "ocr+vlm"}

Pure parsing (room numbers, room ranges, arrows, floors, script/language guess,
phrasebook translation, VLM JSON repair, merging) is at the top and unit-tested.
If Ollama is not running, or the model cannot take images, observations come from
OCR alone. Never blocks the fast loop: it runs on its own worker thread.
"""
from __future__ import annotations

import base64
import json
import re
import time
import unicodedata
import urllib.error
import urllib.request

from . import config

# --------------------------------------------------------------------------
# Pure parsing
# --------------------------------------------------------------------------
# On wayfinding signs an up arrow means "straight ahead", not "upstairs".
ARROWS = {"←": "left", "⬅": "left", "↰": "left", "→": "right", "➡": "right", "↱": "right",
          "↑": "ahead", "⬆": "ahead", "↖": "left", "↗": "right"}
ARROW_GLYPHS = "←⬅↰→➡↱↑⬆↓⬇↖↗"
ARROW_WORDS = [
    ("up", r"\b(upstairs|up the stairs|go up|en haut|à l'étage|étage supérieur|arriba|oben|上)\b|↑"),
    ("down", r"\b(downstairs|go down|en bas|sous-sol|abajo|unten|basement)\b"),
    ("left", r"\b(left|à gauche|gauche|izquierda|links|يسار|左)\b"),
    ("right", r"\b(right|à droite|droite|derecha|rechts|يمين|右)\b"),
    ("ahead", r"\b(straight ahead|ahead|tout droit|en face|todo recto|geradeaus)\b"),
]

ROOM_PREFIX = r"(?:rooms?|rm|salles?|bureaux?|offices?|labs?|sala|salas|raum|räume|zimmer|aula|غرفة|قاعة|室)"
RANGE_RE = re.compile(
    ROOM_PREFIX + r"?\s*([A-Z]?\d{1,4})\s*(?:-|–|—|to|à|a|au|bis|~|～|\.\.)\s*([A-Z]?\d{1,4})", re.I)
ROOM_RE = re.compile(r"(?<!\w)" + ROOM_PREFIX
                     + r"\.?\s*(?:no\.?|n°|#)?\s*([A-Z]{0,2}\d{1,4}[A-Z]?)\b", re.I)
BARE_NUMBER_RE = re.compile(r"^\s*([A-Z]{0,2}\s?\d{2,4}[A-Z]?)\s*$", re.I)
FLOOR_RE = re.compile(
    r"(?:floor|level|étage|niveau|etage|piso|planta|stock|طابق|階)\s*(-?\d+)|(-?\d+)\s*(?:st|nd|rd|th|e|ème|er)?\s*"
    r"(?:floor|étage|niveau|piso|階|楼)", re.I)


def norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", s or "")).strip()


def room_digits(label: str) -> int | None:
    """'204' -> 204, 'B204' -> 204, '2.04' -> 204, 'LT1' -> 1."""
    m = re.findall(r"\d+", label or "")
    return int("".join(m)) if m else None


def parse_room_numbers(text: str) -> list[str]:
    """Room labels in a piece of sign text: 'Room 204' -> ['204']; '204' (alone) -> ['204'].

    Ranges ('Rooms 200-220') are not returned here; see parse_room_range.
    """
    t = norm_text(text)
    if RANGE_RE.search(t) and not ROOM_RE.search(RANGE_RE.sub("", t)):
        return []
    found = [m.group(1).upper() for m in ROOM_RE.finditer(RANGE_RE.sub("", t))]
    if not found:
        m = BARE_NUMBER_RE.match(t)       # a door plate that is just a number
        if m:
            found = [m.group(1).replace(" ", "").upper()]
    return list(dict.fromkeys(found))


def parse_room_range(text: str) -> tuple[int, int] | None:
    """'Rooms 200 to 220' / 'Salles 200-220' / '200–220' -> (200, 220)."""
    m = RANGE_RE.search(norm_text(text))
    if not m:
        return None
    lo, hi = room_digits(m.group(1)), room_digits(m.group(2))
    if lo is None or hi is None:
        return None
    if lo > hi:
        lo, hi = hi, lo
    if hi - lo > 500:     # probably not a room range (e.g. opening hours 0800-1700)
        return None
    return lo, hi


def parse_floor_text(text: str) -> int | None:
    m = FLOOR_RE.search(norm_text(text))
    if not m:
        return None
    return int(m.group(1) or m.group(2))


def detect_arrow(text: str) -> str | None:
    """Arrow glyph or direction word in sign text -> up / down / left / right / ahead."""
    for ch in text or "":
        if ch in ARROWS:
            return ARROWS[ch]
    low = norm_text(text).lower()
    for direction, pat in ARROW_WORDS:
        if re.search(pat, low):
            return direction
    return None


def guess_script_lang(text: str) -> str:
    """Rough language guess from the script and a few keywords."""
    for ch in text:
        o = ord(ch)
        if 0x0600 <= o <= 0x06FF:
            return "ar"
        if 0x3040 <= o <= 0x30FF:
            return "ja"
        if 0x4E00 <= o <= 0x9FFF:
            return "zh"
        if 0x0400 <= o <= 0x04FF:
            return "ru"
    low = text.lower()
    if re.search(r"\b(sortie|salle|salles|toilettes|escalier|ascenseur|étage|entrée|accueil|gauche|droite|bureau|"
                 r"interdit|issue de secours|poussez|tirez|rez-de-chaussée)\b", low):
        return "fr"
    if re.search(r"\b(salida|baño|baños|escalera|ascensor|entrada|planta|izquierda|derecha|aseos)\b", low):
        return "es"
    if re.search(r"\b(ausgang|eingang|treppe|aufzug|links|rechts|stock)\b", low):
        return "de"
    return "en"


# Offline phrasebook for common signs, used when no language model is available.
# key: normalised source text -> {lang: meaning}
PHRASEBOOK: dict[str, dict[str, str]] = {
    "sortie": {"en": "exit", "fr": "sortie"},
    "sortie de secours": {"en": "emergency exit", "fr": "sortie de secours"},
    "issue de secours": {"en": "emergency exit", "fr": "issue de secours"},
    "toilettes": {"en": "toilets", "fr": "toilettes"},
    "wc": {"en": "toilets", "fr": "toilettes"},
    "escalier": {"en": "stairs", "fr": "escalier"},
    "escaliers": {"en": "stairs", "fr": "escaliers"},
    "ascenseur": {"en": "lift", "fr": "ascenseur"},
    "entrée": {"en": "entrance", "fr": "entrée"},
    "accueil": {"en": "reception", "fr": "accueil"},
    "salle": {"en": "room", "fr": "salle"},
    "salles": {"en": "rooms", "fr": "salles"},
    "bureau": {"en": "office", "fr": "bureau"},
    "poussez": {"en": "push", "fr": "poussez"},
    "tirez": {"en": "pull", "fr": "tirez"},
    "rez-de-chaussée": {"en": "ground floor", "fr": "rez-de-chaussée"},
    "étage": {"en": "floor", "fr": "étage"},
    "salida": {"en": "exit", "fr": "sortie"},
    "baños": {"en": "toilets", "fr": "toilettes"},
    "aseos": {"en": "toilets", "fr": "toilettes"},
    "escalera": {"en": "stairs", "fr": "escalier"},
    "ascensor": {"en": "lift", "fr": "ascenseur"},
    "ausgang": {"en": "exit", "fr": "sortie"},
    "exit": {"en": "exit", "fr": "sortie"},
    "toilets": {"en": "toilets", "fr": "toilettes"},
    "stairs": {"en": "stairs", "fr": "escalier"},
    "lift": {"en": "lift", "fr": "ascenseur"},
    "elevator": {"en": "lift", "fr": "ascenseur"},
    "reception": {"en": "reception", "fr": "accueil"},
    "room": {"en": "room", "fr": "salle"},
    "rooms": {"en": "rooms", "fr": "salles"},
    "upstairs": {"en": "upstairs", "fr": "en haut"},
    "مخرج": {"en": "exit", "fr": "sortie"},
    "مخرج طوارئ": {"en": "emergency exit", "fr": "sortie de secours"},
    "دورة المياه": {"en": "toilets", "fr": "toilettes"},
    "حمام": {"en": "toilets", "fr": "toilettes"},
    "مصعد": {"en": "lift", "fr": "ascenseur"},
    "درج": {"en": "stairs", "fr": "escalier"},
    "مدخل": {"en": "entrance", "fr": "entrée"},
    "استقبال": {"en": "reception", "fr": "accueil"},
    "出口": {"en": "exit", "fr": "sortie"},
    "非常口": {"en": "emergency exit", "fr": "sortie de secours"},
    "トイレ": {"en": "toilets", "fr": "toilettes"},
    "お手洗い": {"en": "toilets", "fr": "toilettes"},
    "化粧室": {"en": "toilets", "fr": "toilettes"},
    "洗手间": {"en": "toilets", "fr": "toilettes"},
    "厕所": {"en": "toilets", "fr": "toilettes"},
    "エレベーター": {"en": "lift", "fr": "ascenseur"},
    "电梯": {"en": "lift", "fr": "ascenseur"},
    "階段": {"en": "stairs", "fr": "escalier"},
    "楼梯": {"en": "stairs", "fr": "escalier"},
    "入口": {"en": "entrance", "fr": "entrée"},
    "受付": {"en": "reception", "fr": "accueil"},
}
# Which "place" (navigator goal) a meaning refers to.
PLACE_OF_MEANING = {"exit": "exit", "emergency exit": "exit", "toilets": "toilet", "stairs": "stairs",
                    "lift": "lift", "entrance": "entrance", "reception": "reception"}


FLOOR_WORD = {"en": "floor {n}", "fr": "étage {n}", "es": "planta {n}", "de": "Stock {n}"}


def phrasebook_translate(text: str, target: str = "en") -> str | None:
    """Word-by-word phrasebook translation; None if no known word was found.

    'Sortie' -> 'exit'; 'Salles 200-220' -> 'rooms 200-220'; 'مخرج' -> 'exit'; '2e étage' -> 'floor 2'.
    """
    t = norm_text(text)
    floor_hit = False
    m = FLOOR_RE.search(t)
    if m:
        n = m.group(1) or m.group(2)
        t = (t[:m.start()] + FLOOR_WORD.get(target[:2], FLOOR_WORD["en"]).format(n=n) + t[m.end():]).strip()
        floor_hit = True
    low = t.lower().strip(" .:!→←↑↓")
    if low in PHRASEBOOK:
        return PHRASEBOOK[low].get(target, PHRASEBOOK[low]["en"])
    # Longest known phrase inside the text (Arabic / CJK, often written without spaces).
    for key in sorted(PHRASEBOOK, key=len, reverse=True):
        if len(key) >= 2 and guess_script_lang(key) in ("ar", "zh", "ja", "ru") and key in t:
            rest = t.replace(key, "").strip(" .:!→←↑↓")
            meaning = PHRASEBOOK[key].get(target, PHRASEBOOK[key]["en"])
            return f"{meaning} {rest}".strip() if rest else meaning
    words = re.findall(r"[\w'-]+|\S", t)
    hit = False
    out = []
    for w in words:
        k = w.lower()
        if k in PHRASEBOOK:
            out.append(PHRASEBOOK[k].get(target, PHRASEBOOK[k]["en"]))
            hit = True
        else:
            out.append(w)
    if not hit and not floor_hit:
        return None
    return re.sub(r"\s+([-–,.])\s*", r"\1", " ".join(out))


def place_from_text(text: str) -> str | None:
    """Which navigation place a sign points to, from any language ('Sortie' -> 'exit')."""
    meaning = (phrasebook_translate(text, "en") or text).lower()
    for m, place in PLACE_OF_MEANING.items():
        if re.search(r"\b" + re.escape(m) + r"\b", meaning):
            return place
    return None


def side_from_x(cx: float, w: float) -> str:
    if cx < w * 0.4:
        return "left"
    if cx > w * 0.6:
        return "right"
    return "centre"


def estimate_distance_m(box_h_frac: float, text_h_m: float = 0.075) -> float:
    """Rough distance to a door plate / sign from the height of its text box.

    A phone camera's vertical field of view is ~50 deg, so the frame is ~0.93 m tall
    at 1 m. Text boxes of ~7.5 cm (plate text plus OCR padding) give d = 0.08 / fraction.
    """
    if box_h_frac <= 0:
        return 10.0
    return float(round(max(0.5, min(15.0, text_h_m / (0.93 * float(box_h_frac)))), 1))


def strip_arrows(text: str) -> str:
    return re.sub(r"\s*[" + ARROW_GLYPHS + r"]\s*", " ", text or "").strip()


def extract_json(text: str) -> dict | None:
    """Pull the first JSON object out of a model reply (handles ```json fences and trailing text)."""
    if not text:
        return None
    text = re.sub(r"```(?:json)?", "", text)
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    chunk = text[start:i + 1]
                    try:
                        return json.loads(chunk)
                    except json.JSONDecodeError:
                        try:   # common model mistakes: trailing commas, single quotes
                            fixed = re.sub(r",\s*([}\]])", r"\1", chunk)
                            return json.loads(fixed)
                        except json.JSONDecodeError:
                            break
        start = text.find("{", start + 1)
    return None


def empty_observation(t: float | None = None) -> dict:
    return {"t": t if t is not None else time.time(), "signs": [], "doors": [],
            "stairs": {"seen": False}, "lift": {"seen": False}, "landmarks": [], "answer": None,
            "source": "none"}


def group_lines(items: list[dict]) -> list[dict]:
    """Join OCR lines that belong to one sign (stacked, overlapping horizontally).

    Bare numbers are door plates and are never joined.
    """
    blocks: list[dict] = []
    for it in sorted(items, key=lambda i: (i["box"][1], i["box"][0])):
        text = norm_text(it.get("text", ""))
        if not text:
            continue
        x1, y1, x2, y2 = it["box"]
        lh = max(1.0, y2 - y1)
        target = None
        if not BARE_NUMBER_RE.match(text):
            for b in blocks:
                bx1, by1, bx2, by2 = b["box"]
                if BARE_NUMBER_RE.match(b["text"]):
                    continue
                ov = min(x2, bx2) - max(x1, bx1)
                if ov > 0.3 * min(x2 - x1, bx2 - bx1) and 0 <= y1 - by2 < 0.8 * lh:
                    target = b
                    break
        if target:
            bx1, by1, bx2, by2 = target["box"]
            target["text"] += " " + text
            target["box"] = (min(x1, bx1), by1, max(x2, bx2), max(y2, by2))
            target["line_h"] = max(target["line_h"], lh)
            target["conf"] = min(target["conf"], it.get("conf", 1.0))
        else:
            blocks.append({"text": text, "box": (x1, y1, x2, y2), "conf": it.get("conf", 1.0), "line_h": lh})
    return blocks


def observation_from_ocr(items: list[dict], w: float, h: float, user_lang: str = "en",
                         t: float | None = None) -> dict:
    """Build an observation from OCR items [{"text", "box": (x1,y1,x2,y2), "conf"}].

    Bare numbers become doors; everything else becomes a sign with an arrow, side,
    room range, floor, guessed language and phrasebook meaning.
    """
    obs = empty_observation(t)
    obs["source"] = "ocr"
    items = [i for i in items if i.get("conf", 1.0) >= config.OCR_MIN_CONF]
    for it in group_lines(items):
        text = it["text"]
        x1, y1, x2, y2 = it["box"]
        side = side_from_x((x1 + x2) / 2, w)
        dist = estimate_distance_m(it["line_h"] / h)
        rooms = parse_room_numbers(text)
        rng = parse_room_range(text)
        if rooms and not rng and len(text) <= 14:
            for r in rooms:
                obs["doors"].append({"label": r, "side": side, "approx_m": dist})
            continue
        lang = guess_script_lang(text)
        meaning = phrasebook_translate(strip_arrows(text), user_lang) if lang != user_lang[:2] else None
        sign = {"text": text, "lang": lang, "meaning": meaning, "arrow": detect_arrow(text),
                "side": side, "approx_m": dist}
        if rng:
            sign["rooms"] = list(rng)
        fl = parse_floor_text(text)
        if fl is not None:
            sign["floor"] = fl
        place = place_from_text(text)
        if place:
            sign["place"] = place
            if place == "stairs":
                obs["stairs"] = {"seen": True, "side": side, "approx_m": dist, "direction": sign["arrow"]}
            if place == "lift":
                obs["lift"] = {"seen": True, "side": side, "approx_m": dist}
        obs["signs"].append(sign)
    obs["signs"] = merge_sign_lines(obs["signs"])
    return obs


def merge_sign_lines(signs: list[dict]) -> list[dict]:
    """OCR splits a sign into lines; join an arrow-only line into its neighbour on the same side."""
    out: list[dict] = []
    for s in signs:
        if out and len(s["text"]) <= 2 and s.get("arrow") and out[-1]["side"] == s["side"] and not out[-1].get("arrow"):
            out[-1]["arrow"] = s["arrow"]
            out[-1]["text"] += " " + s["text"]
            continue
        out.append(s)
    return out


def _clean_side(v) -> str:
    v = str(v or "").lower()
    if "left" in v:
        return "left"
    if "right" in v:
        return "right"
    return "centre"


def merge_vlm(obs: dict, vlm: dict | None) -> dict:
    """Merge a (possibly sloppy) vision-model JSON into an OCR observation.

    OCR wins for exact text and room numbers; the model adds meaning (translation),
    stairs/lift/doors it can see, landmarks and the answer to a question.
    """
    if not vlm or not isinstance(vlm, dict):
        return obs
    obs = json.loads(json.dumps(obs))  # copy
    obs["source"] = "ocr+vlm"
    known = {s["text"].lower(): s for s in obs["signs"]}
    for s in vlm.get("signs") or []:
        if not isinstance(s, dict) or not s.get("text"):
            continue
        text = norm_text(str(s["text"]))
        match = known.get(text.lower()) or next(
            (k for k_text, k in known.items() if text.lower() in k_text or k_text in text.lower()), None)
        if match:
            if s.get("meaning"):
                match["meaning"] = norm_text(str(s["meaning"]))
            if not match.get("arrow") and s.get("arrow") in ("up", "down", "left", "right", "ahead"):
                match["arrow"] = s["arrow"]
            continue
        sign = {"text": text, "lang": s.get("lang") or guess_script_lang(text),
                "meaning": norm_text(str(s.get("meaning") or "")) or None,
                "arrow": s.get("arrow") if s.get("arrow") in ("up", "down", "left", "right", "ahead")
                else detect_arrow(text), "side": _clean_side(s.get("side"))}
        rng = parse_room_range(text) or parse_room_range(sign["meaning"] or "")
        if rng:
            sign["rooms"] = list(rng)
        place = place_from_text(text) or place_from_text(sign["meaning"] or "")
        if place:
            sign["place"] = place
        obs["signs"].append(sign)
    labels = {d["label"] for d in obs["doors"]}
    for d in vlm.get("doors") or []:
        if not isinstance(d, dict):
            continue
        label = str(d.get("label") or "").strip().upper()
        if label and label not in labels and re.fullmatch(r"[A-Z]{0,2}\d{1,4}[A-Z]?", label):
            obs["doors"].append({"label": label, "side": _clean_side(d.get("side")),
                                 "approx_m": _num(d.get("approx_m"), 5.0)})
            labels.add(label)
    st = vlm.get("stairs")
    if isinstance(st, dict) and st.get("seen") and not obs["stairs"].get("seen"):
        obs["stairs"] = {"seen": True, "side": _clean_side(st.get("side")), "approx_m": _num(st.get("approx_m"), 4.0),
                         "direction": st.get("direction") if st.get("direction") in ("up", "down") else None}
    lf = vlm.get("lift")
    if isinstance(lf, dict) and lf.get("seen") and not obs["lift"].get("seen"):
        obs["lift"] = {"seen": True, "side": _clean_side(lf.get("side")), "approx_m": _num(lf.get("approx_m"), 4.0)}
    lms = vlm.get("landmarks")
    if isinstance(lms, list):
        obs["landmarks"] = [norm_text(str(x)) for x in lms if x][:5]
    if vlm.get("answer"):
        obs["answer"] = norm_text(str(vlm["answer"]))
    return obs


def _num(v, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


LANG_NAMES = {"en": "English", "fr": "French", "es": "Spanish", "pt": "Portuguese", "de": "German",
              "ar": "Arabic", "yo": "Yoruba", "ha": "Hausa", "ig": "Igbo", "sw": "Swahili",
              "zh": "Chinese", "ja": "Japanese"}


def build_vlm_prompt(user_lang: str, ocr_texts: list[str], question: str | None = None) -> str:
    lang = LANG_NAMES.get(user_lang[:2], "English")
    hint = "; ".join(ocr_texts[:12]) if ocr_texts else "none"
    q = (f'The user asks: "{question}". Put a short spoken answer (max 2 sentences, in {lang}) in "answer". '
         if question else 'Set "answer" to null. ')
    return (
        "You are the eyes of a blind person walking with a chest-mounted camera. "
        "Look at the image and report only what is visible. Never say it is safe to cross a road. "
        f"OCR read this text: {hint}. "
        "Return ONLY a JSON object with keys: "
        '"signs": [{"text": exact text, "lang": 2-letter code, "meaning": meaning in ' + lang + ', '
        '"arrow": "up"|"down"|"left"|"right"|"ahead"|null, "side": "left"|"centre"|"right"}], '
        '"doors": [{"label": room number or null, "side", "approx_m"}], '
        '"stairs": {"seen": bool, "side", "approx_m", "direction": "up"|"down"|null}, '
        '"lift": {"seen": bool, "side"}, "landmarks": [short noun phrases], "answer". ' + q
        + "If unsure, leave a field empty rather than guess.")


def build_translate_prompt(texts: list[str], user_lang: str) -> str:
    lang = LANG_NAMES.get(user_lang[:2], "English")
    return ("Translate each sign text into " + lang + " as a short phrase. "
            'Return ONLY JSON: {"signs": [{"text": original, "lang": 2-letter source code, "meaning": translation}]}. '
            "Texts: " + json.dumps(texts, ensure_ascii=False))


# --------------------------------------------------------------------------
# Ollama client (local HTTP API, stdlib only)
# --------------------------------------------------------------------------
class Ollama:
    def __init__(self, url: str = config.OLLAMA_URL, model: str = config.OLLAMA_MODEL,
                 timeout: float = config.OLLAMA_TIMEOUT_S):
        self.url = url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.vision: bool | None = None    # unknown until checked
        self.available: bool | None = None
        self.checked_at = 0.0

    def _post(self, path: str, body: dict, timeout: float | None = None) -> dict:
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def check(self) -> bool:
        """Is Ollama up with our model, and can the model take images? Re-checked every 30 s if down."""
        if self.available and time.time() - self.checked_at < 300:
            return True
        if self.available is False and time.time() - self.checked_at < 30:
            return False
        self.checked_at = time.time()
        try:
            info = self._post("/api/show", {"model": self.model}, timeout=3)
            caps = info.get("capabilities")
            if isinstance(caps, list):
                self.vision = "vision" in caps
            else:   # older Ollama: look for a projector / clip in the model details
                fam = json.dumps(info.get("details", {})).lower() + str(info.get("projector_info", ""))
                self.vision = bool(info.get("projector_info")) or "clip" in fam or "mllama" in fam
            self.available = True
        except Exception:
            self.available = False
        return bool(self.available)

    def chat(self, prompt: str, image_jpeg: bytes | None = None, json_mode: bool = True) -> str:
        msg = {"role": "user", "content": prompt}
        if image_jpeg is not None:
            msg["images"] = [base64.b64encode(image_jpeg).decode()]
        body = {"model": self.model, "messages": [msg], "stream": False, "keep_alive": "30m",
                "options": {"temperature": 0.1, "num_predict": 400}}
        if json_mode:
            body["format"] = "json"
        try:
            return self._post("/api/chat", body)["message"]["content"]
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="ignore")
            if image_jpeg is not None and ("image" in detail.lower() or "vision" in detail.lower()):
                self.vision = False     # model can't take images: fall back to OCR-only
            raise RuntimeError(f"Ollama error {e.code}: {detail[:200]}") from e


# --------------------------------------------------------------------------
# OCR (lazy)
# --------------------------------------------------------------------------
class OCR:
    """EasyOCR, one Reader per language group (e.g. 'en,fr;ar,en')."""

    def __init__(self, groups: str = config.OCR_LANGS):
        try:
            import easyocr
        except ImportError as e:
            raise config.missing_dep("easyocr") from e
        config.EASYOCR_DIR.mkdir(parents=True, exist_ok=True)
        self.readers = []
        for g in [x for x in groups.split(";") if x.strip()]:
            langs = [l.strip() for l in g.split(",") if l.strip()]
            self.readers.append(easyocr.Reader(langs, gpu=config.OCR_GPU, model_storage_directory=str(config.EASYOCR_DIR),
                                               download_enabled=not config.OFFLINE, verbose=False))

    def __call__(self, img) -> list[dict]:
        import numpy as np
        arr = np.asarray(img)
        items: list[dict] = []
        for r in self.readers:
            for pts, text, conf in r.readtext(arr, paragraph=False):
                xs, ys = [float(p[0]) for p in pts], [float(p[1]) for p in pts]
                box = (min(xs), min(ys), max(xs), max(ys))
                # Keep the best reading where two readers saw the same place.
                dup = next((i for i in items if _overlap(i["box"], box) > 0.5), None)
                if dup and dup["conf"] >= conf:
                    continue
                if dup:
                    items.remove(dup)
                items.append({"text": str(text), "box": box, "conf": float(conf)})
        return items


def _overlap(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return ix * iy / area if area > 0 else 0.0


class FakeOCR:
    """DEMO_MODE: a scripted walk past signs and doors (one step per call)."""

    SCRIPT = [
        [],
        [{"text": "Salles 200-220", "box": (250, 60, 420, 88), "conf": 0.9},
         {"text": "2e étage", "box": (270, 92, 400, 118), "conf": 0.9}],
        [{"text": "Escalier", "box": (120, 120, 230, 140), "conf": 0.9}],
        [{"text": "Escalier", "box": (200, 110, 330, 150), "conf": 0.9}],
        [],
        [{"text": "201", "box": (520, 180, 556, 192), "conf": 0.9}],
        [{"text": "202", "box": (520, 180, 556, 193), "conf": 0.9}],
        [{"text": "203", "box": (512, 176, 560, 190), "conf": 0.9}],
        [{"text": "204", "box": (505, 170, 560, 185), "conf": 0.9}],
        [{"text": "204", "box": (470, 150, 590, 190), "conf": 0.95}],
        [],
        [{"text": "Sortie →", "box": (300, 50, 440, 80), "conf": 0.9}],
    ]

    # Played once after the outdoor leg hands over at a building: finding its entrance.
    ENTRANCE = [
        [],
        [{"text": "Entrée →", "box": (300, 60, 420, 90), "conf": 0.9}],
        [{"text": "Entrée", "box": (260, 120, 420, 175), "conf": 0.95}],
    ]

    def __init__(self):
        self.i = 0
        self.reverse = False      # the return trip walks the script backwards
        self.queue: list[list[dict]] = []
        self.paused = False       # outdoors in the demo: no indoor signs

    def play(self, frames: list[list[dict]]) -> None:
        """Show these OCR results next, before going on with the script."""
        self.queue.extend(frames)

    def __call__(self, img=None) -> list[dict]:
        if self.queue:
            return self.queue.pop(0)
        if self.paused:
            return []
        items = self.SCRIPT[self.i % len(self.SCRIPT)]
        self.i += -1 if self.reverse else 1
        return items


# --------------------------------------------------------------------------
# Slow loop
# --------------------------------------------------------------------------
class SlowLoop:
    _shared: dict = {}

    def __init__(self, demo: bool = config.DEMO_MODE):
        self.demo = demo
        self.fake_ocr = FakeOCR() if demo else None
        self.ollama = self._shared.setdefault("ollama", Ollama()) if (config.USE_VLM and not demo) else None

    @classmethod
    def load_models(cls) -> None:
        if "ocr" not in cls._shared:
            cls._shared["ocr"] = OCR()

    @classmethod
    def warm_up_vlm(cls) -> str:
        """Check Ollama and load the model into memory so the first answer is fast."""
        if not config.USE_VLM:
            return "vision model disabled"
        ol = cls._shared.setdefault("ollama", Ollama())
        if not ol.check():
            raise RuntimeError(f"Ollama not reachable at {ol.url} or model '{ol.model}' not pulled "
                               f"(run: ollama pull {ol.model}). Using OCR-only observations.")
        ol.chat("Reply with the word OK.", json_mode=False)
        return f"{ol.model} ({'vision' if ol.vision else 'text only: OCR-only observations'})"

    def vision_ready(self) -> bool:
        return bool(self.ollama and self.ollama.available and self.ollama.vision)

    def observe(self, jpeg: bytes, user_lang: str = "en", question: str | None = None,
                use_vlm: bool = True) -> dict:
        """One observation from one frame. Synchronous: call it in a worker thread."""
        t0 = time.time()
        if self.demo:
            obs = observation_from_ocr(self.fake_ocr(), 640, 480, user_lang, t0)
            if question:
                obs["answer"] = None    # demo has no VLM; the caller falls back
            obs["latency_s"] = round(time.time() - t0, 3)
            return obs
        from .fast_loop import decode_jpeg
        img = decode_jpeg(jpeg)
        w, h = img.size
        try:
            self.load_models()
            items = self._shared["ocr"](img)
        except Exception as e:
            items = []
            self._shared["ocr_error"] = str(e)
        obs = observation_from_ocr(items, w, h, user_lang, t0)
        if use_vlm and self.ollama and self.ollama.check():
            texts = [i["text"] for i in items]
            try:
                if self.ollama.vision:
                    reply = self.ollama.chat(build_vlm_prompt(user_lang, texts, question), jpeg)
                    obs = merge_vlm(obs, extract_json(reply))
                elif texts:     # text-only model: translate the OCR text
                    reply = self.ollama.chat(build_translate_prompt(texts, user_lang))
                    obs = merge_vlm(obs, extract_json(reply))
                    obs["source"] = "ocr+llm"
            except Exception as e:
                obs["vlm_error"] = str(e)[:200]
        obs["latency_s"] = round(time.time() - t0, 3)
        return obs

    def status(self) -> str:
        parts = []
        if "ocr" in self._shared:
            parts.append("OCR")
        if self.ollama and self.ollama.available:
            parts.append(f"{self.ollama.model}{' (vision)' if self.ollama.vision else ' (text only)'}")
        elif self.ollama:
            parts.append("no Ollama")
        return " + ".join(parts) or "slow loop not loaded"


def sign_sentence(sign: dict, user_lang: str = "en") -> str:
    """How a sign is spoken: 'The sign says Sortie, exit, to the right.' / 'Sign: Toilets, on your left.'"""
    from .i18n import direction_words, t
    arrow = sign.get("arrow")
    where = direction_words(arrow, user_lang) if arrow else direction_words("pos_" + sign.get("side", "centre"), user_lang)
    text = strip_arrows(sign["text"])
    meaning = strip_arrows(sign.get("meaning") or "")
    to = {"fr": "à", "es": "a", "de": "bis"}.get(user_lang[:2], "to")
    meaning = re.sub(r"(\d)\s*[-–]\s*(\d)", rf"\1 {to} \2", meaning)
    src = (sign.get("lang") or user_lang)[:2]
    if meaning and src in ("ar", "zh", "ja", "ru", "ko") and src != user_lang[:2]:
        # The phone voice can't pronounce another script: say the language and the meaning.
        from .i18n import language_name
        return t("sign_says_script", user_lang, language=language_name(src, user_lang), meaning=meaning, where=where)
    if meaning and meaning.lower() != text.lower() and src != user_lang[:2]:
        return t("sign_says_tr", user_lang, text=text, meaning=meaning, where=where)
    text = re.sub(r"(\d)\s*[-–]\s*(\d)", rf"\1 {to} \2", text)
    return t("sign_says", user_lang, text=text, where=where)


if __name__ == "__main__":
    loop = SlowLoop(demo=True)
    for _ in range(11):
        o = loop.observe(b"", "en")
        print(json.dumps({k: o[k] for k in ("signs", "doors", "stairs")}, ensure_ascii=False))
        for s in o["signs"]:
            print("   say:", sign_sentence(s, "en"))
    print(extract_json('Sure! ```json\n{"signs": [{"text": "Sortie", "meaning": "Exit",}]}\n```'))
