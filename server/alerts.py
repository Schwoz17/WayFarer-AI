"""Alert player: phrases, priority, per-object cooldown, fatigue control, safety wording.

The phone does the actual playing (panned tone + speechSynthesis); this module
decides *what* to send and *whether* to send it. All of it is pure logic.

Priority: alerts (0) > navigation instructions (1) > answers (2). The phone
cuts off any speech when an alert arrives.
"""
from __future__ import annotations

import re

from . import config

PRIORITY = {"alert": 0, "guide": 1, "answer": 2}

# Short labels for alert phrases, per language. Unknown languages fall back to English.
LABELS = {
    "en": {"person": "Person", "car": "Car", "bus": "Bus", "truck": "Truck", "motorcycle": "Motorbike",
           "bicycle": "Bicycle", "train": "Train", "dog": "Dog", "horse": "Horse", "cow": "Cow", "cat": "Cat",
           "chair": "Chair", "bench": "Bench", "dining table": "Table", "potted plant": "Plant",
           "fire hydrant": "Hydrant", "suitcase": "Suitcase", "couch": "Sofa", "obstacle": "Obstacle",
           "head": "Head-level obstacle", "stairs": "Stairs", "_": "Obstacle"},
    "fr": {"person": "Personne", "car": "Voiture", "bus": "Bus", "truck": "Camion", "motorcycle": "Moto",
           "bicycle": "Vélo", "dog": "Chien", "chair": "Chaise", "bench": "Banc", "dining table": "Table",
           "obstacle": "Obstacle", "head": "Obstacle à hauteur de tête", "stairs": "Escalier", "_": "Obstacle"},
    "es": {"person": "Persona", "car": "Coche", "bus": "Autobús", "truck": "Camión", "motorcycle": "Moto",
           "bicycle": "Bicicleta", "dog": "Perro", "chair": "Silla", "obstacle": "Obstáculo",
           "head": "Obstáculo a la altura de la cabeza", "stairs": "Escaleras", "_": "Obstáculo"},
    "pt": {"person": "Pessoa", "car": "Carro", "bus": "Ônibus", "truck": "Caminhão", "motorcycle": "Moto",
           "bicycle": "Bicicleta", "dog": "Cão", "chair": "Cadeira", "obstacle": "Obstáculo",
           "head": "Obstáculo na altura da cabeça", "stairs": "Escada", "_": "Obstáculo"},
    "de": {"person": "Person", "car": "Auto", "bus": "Bus", "truck": "Lastwagen", "motorcycle": "Motorrad",
           "bicycle": "Fahrrad", "dog": "Hund", "chair": "Stuhl", "obstacle": "Hindernis",
           "head": "Hindernis auf Kopfhöhe", "stairs": "Treppe", "_": "Hindernis"},
    "ar": {"person": "شخص", "car": "سيارة", "bus": "حافلة", "truck": "شاحنة", "motorcycle": "دراجة نارية",
           "bicycle": "دراجة", "dog": "كلب", "chair": "كرسي", "obstacle": "عائق",
           "head": "عائق بمستوى الرأس", "stairs": "درج", "_": "عائق"},
}
SIDES = {
    "en": {"left": "left", "right": "right", "centre": "ahead", "approaching": "approaching"},
    "fr": {"left": "à gauche", "right": "à droite", "centre": "devant", "approaching": "approche"},
    "es": {"left": "a la izquierda", "right": "a la derecha", "centre": "delante", "approaching": "se acerca"},
    "pt": {"left": "à esquerda", "right": "à direita", "centre": "à frente", "approaching": "aproximando"},
    "de": {"left": "links", "right": "rechts", "centre": "vorne", "approaching": "kommt näher"},
    "ar": {"left": "يسار", "right": "يمين", "centre": "أمامك", "approaching": "يقترب"},
}


def phrase(ev: dict, lang: str = "en") -> str:
    """Two- to four-word alert phrase, e.g. 'Person approaching, left' or 'Chair ahead'."""
    lang = lang if lang in LABELS else "en"
    labels, sides = LABELS[lang], SIDES[lang]
    label = labels.get(ev.get("kind"), LABELS["en"].get(ev.get("kind")) if lang == "en" else None) \
        or labels["_"]
    side = sides.get(ev.get("side", "centre"), sides["centre"])
    if ev.get("approaching"):
        sep = " " if ev.get("side", "centre") == "centre" else ", "
        return f"{label} {sides['approaching']}{sep}{side}"
    if ev.get("side", "centre") == "centre":
        return f"{label} {side}"
    return f"{label}, {side}"


class Cooldown:
    """One alert per key per `seconds`."""

    def __init__(self, seconds: float = config.ALERT_COOLDOWN_S):
        self.seconds = seconds
        self.last: dict[str, float] = {}

    def ready(self, key: str, now: float) -> bool:
        t = self.last.get(key)
        return t is None or now - t >= self.seconds

    def mark(self, key: str, now: float) -> None:
        self.last[key] = now
        if len(self.last) > 256:   # forget very old keys
            for k in [k for k, v in self.last.items() if now - v > 60]:
                del self.last[k]

    def allow(self, key: str, now: float) -> bool:
        if self.ready(key, now):
            self.mark(key, now)
            return True
        return False


class Stillness:
    """Is the user standing still? Based on the phone's step counter."""

    def __init__(self, after_s: float = config.STATIONARY_AFTER_S):
        self.after_s = after_s
        self.steps: int | None = None
        self.changed_at: float | None = None

    def update(self, steps: int | None, now: float) -> None:
        if steps is None:
            return
        if self.steps is None or steps != self.steps:
            self.steps, self.changed_at = steps, now

    def stationary(self, now: float) -> bool:
        if self.changed_at is None:      # no step data yet: assume walking (safer)
            return False
        return now - self.changed_at >= self.after_s


def is_minor(ev: dict) -> bool:
    """Minor = a static object. Approaching people/vehicles are never minor."""
    return not ev.get("approaching")


class AlertPolicy:
    """Fatigue control: per-object cooldown, mute minor objects while stationary,
    and at most `max_per_frame` alerts per frame (most urgent first)."""

    def __init__(self, cooldown_s: float = config.ALERT_COOLDOWN_S, max_per_frame: int = 1):
        self.cooldown = Cooldown(cooldown_s)
        self.max_per_frame = max_per_frame
        self.last_urgency: dict[str, tuple[int, bool]] = {}   # key -> (urgency, approaching) last sent

    def _escalated(self, ev: dict) -> bool:
        """More urgent than what we last said about this object (e.g. it started approaching)."""
        prev = self.last_urgency.get(ev["key"])
        return prev is not None and (ev.get("urgency", 1) > prev[0] or (ev.get("approaching") and not prev[1]))

    def filter(self, events: list[dict], now: float, stationary: bool = False) -> list[dict]:
        out = []
        for ev in sorted(events, key=lambda e: -e.get("urgency", 1)):
            if stationary and is_minor(ev):
                continue
            escalated = self._escalated(ev)
            if not escalated and not self.cooldown.ready(ev["key"], now):
                continue
            # The same object seen as a different kind (e.g. depth + YOLO) shares a short cooldown.
            if not escalated and not self.cooldown.ready(f"kind:{ev['kind']}:{ev.get('side')}", now):
                continue
            self.last_urgency[ev["key"]] = (ev.get("urgency", 1), bool(ev.get("approaching")))
            self.cooldown.mark(ev["key"], now)
            self.cooldown.mark(f"kind:{ev['kind']}:{ev.get('side')}", now)
            out.append(ev)
            if len(out) >= self.max_per_frame:
                break
        return out


# --------------------------------------------------------------------------
# Safety wording: Wayfarer never says a road is safe to cross.
# --------------------------------------------------------------------------
_UNSAFE = re.compile(
    r"\b(it'?s|it is|you(?:'re| are)?|now|all)?\s*(?:totally |completely |perfectly )?"
    r"(safe|clear|okay|ok|fine)\s+to\s+(cross|go across|walk across)\b[^.!?]*[.!?]?", re.I)
_UNSAFE_FR = re.compile(r"(vous pouvez traverser|traversez maintenant|sans danger pour traverser)[^.!?]*[.!?]?", re.I)
SAFE_REPLACEMENT = "I can't tell you when it is safe to cross. I only report what I see."


def sanitize_speech(text: str) -> str:
    """Replace any 'safe to cross' style claim with a neutral statement."""
    if not text:
        return text
    new = _UNSAFE.sub(SAFE_REPLACEMENT + " ", text)
    new = _UNSAFE_FR.sub(SAFE_REPLACEMENT + " ", new)
    return re.sub(r"\s+", " ", new).strip()


if __name__ == "__main__":
    pol = AlertPolicy()
    ev = {"kind": "person", "side": "left", "urgency": 2, "key": "trk1", "approaching": True}
    for t in (0.0, 1.0, 3.1):
        sent = pol.filter([ev], t)
        print(f"t={t}: {[phrase(e) for e in sent]}")
    print(phrase(ev, "fr"))
    print(sanitize_speech("No cars visible. It is safe to cross now."))
