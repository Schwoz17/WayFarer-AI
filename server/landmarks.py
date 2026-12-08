"""Landmark log and return trip.

On the way in, every confirmed landmark (sign, door, stairs, lift, turn) is logged
silently with time, compass heading, steps since the previous landmark and a frame
embedding. "Take me back" reverses the log (left <-> right, up <-> down) and confirms
each landmark by matching the live frame embedding, the OCR text, or seeing the
stairs again, before giving the next instruction.

Privacy: frames are never stored, only labels, headings, step counts and embeddings,
kept in memory and dropped at the end of the trip unless the user saves the route.

Pure logic (no models, no I/O) except the embedders and save_route at the bottom.
"""
from __future__ import annotations

import io
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import config
from .i18n import side_words, t

SWAP_SIDE = {"left": "right", "right": "left", "centre": "centre", None: None}
SWAP_DIR = {"up": "down", "down": "up", "left": "right", "right": "left", "ahead": "ahead", None: None}


# --------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------
def heading_delta(a: float, b: float) -> float:
    """Signed smallest angle from heading a to heading b, in (-180, 180]. Positive = turned right."""
    d = (b - a) % 360
    return d - 360 if d > 180 else d


def cosine(a, b) -> float:
    if a is None or b is None:
        return 0.0
    a, b = np.asarray(a, dtype=np.float32), np.asarray(b, dtype=np.float32)
    if a.shape != b.shape:
        return 0.0
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    return float(a @ b / (na * nb)) if na > 0 and nb > 0 else 0.0


class TurnDetector:
    """Emits 'left' / 'right' when the compass heading settles >= `min_turn` degrees away
    from the reference for `settle_s` seconds (one corner = one turn landmark)."""

    def __init__(self, min_turn: float = 60.0, settle_s: float = 1.5):
        self.min_turn = min_turn
        self.settle_s = settle_s
        self.ref: float | None = None
        self.cand: float | None = None
        self.cand_t = 0.0

    def update(self, heading: float | None, now: float) -> str | None:
        if heading is None:
            return None
        if self.ref is None:
            self.ref = heading
            return None
        d = heading_delta(self.ref, heading)
        if abs(d) < self.min_turn:
            self.cand = None
            return None
        if self.cand is None or abs(heading_delta(self.cand, heading)) > 25:
            self.cand, self.cand_t = heading, now
            return None
        if now - self.cand_t >= self.settle_s:
            self.ref, self.cand = heading, None
            return "right" if d > 0 else "left"
        return None


@dataclass
class LandmarkLog:
    entries: list = field(default_factory=list)
    start_steps: int | None = None
    start_heading: float | None = None
    start_t: float = field(default_factory=time.time)
    start_embedding: list | None = None
    dedupe_s: float = 10.0

    def start(self, steps: int | None, heading: float | None, embedding=None) -> None:
        self.entries.clear()
        self.start_steps, self.start_heading, self.start_t = steps, heading, time.time()
        self.start_embedding = list(embedding) if embedding is not None else None

    def add(self, kind: str, label: str, side: str | None = None, heading: float | None = None,
            steps: int | None = None, embedding=None, now: float | None = None, **extra) -> dict | None:
        """Log one landmark. Returns the entry, or None if it duplicates the previous one."""
        now = time.time() if now is None else now
        if self.entries:
            last = self.entries[-1]
            if last["kind"] == kind and last["label"].lower() == label.lower() and now - last["t"] < self.dedupe_s:
                if embedding is not None and last.get("embedding") is None:
                    last["embedding"] = list(map(float, embedding))
                return None
        prev_steps = self.entries[-1].get("_steps_abs") if self.entries else self.start_steps
        steps_since = (steps - prev_steps) if (steps is not None and prev_steps is not None) else None
        entry = {"id": len(self.entries) + 1, "t": now, "kind": kind, "label": label, "side": side,
                 "heading_deg": heading, "steps_since_prev": steps_since, "_steps_abs": steps,
                 "embedding": list(map(float, embedding)) if embedding is not None else None}
        entry.update({k: v for k, v in extra.items() if v is not None})
        if kind == "turn":
            entry["turn"] = extra.get("turn") or label.split()[-1]
        self.entries.append(entry)
        return entry

    def public(self) -> list[dict]:
        """Entries as in SPEC.md (no internal fields)."""
        return [{k: v for k, v in e.items() if not k.startswith("_")} for e in self.entries]


def reverse_route(entries: list[dict], at_last: bool = True, steps_now: int | None = None,
                  start_steps: int | None = None, start_embedding=None) -> list[dict]:
    """The return plan: landmarks in reverse order with left/right and up/down swapped.

    at_last=True: the user is standing at the last landmark (e.g. arrived at the room),
    so it is skipped. Each target carries the steps expected to reach it.
    The plan always ends with the start point.
    """
    if not entries:
        return []
    plan = []
    idx = list(range(len(entries) - 1, -1, -1))
    if at_last:
        idx = idx[1:]
        prev_steps_way_in = entries[-1].get("steps_since_prev")
    else:
        last_abs = entries[-1].get("_steps_abs")
        prev_steps_way_in = (steps_now - last_abs) if (steps_now is not None and last_abs is not None) else None
    for k in idx:
        e = entries[k]
        # steps from this landmark to the next one on the way in = steps to walk back to it
        expected = prev_steps_way_in
        target = {"kind": e["kind"], "label": e["label"], "side": SWAP_SIDE.get(e.get("side"), e.get("side")),
                  "steps_expected": expected, "embedding": e.get("embedding"),
                  "heading_deg": (e["heading_deg"] + 180) % 360 if e.get("heading_deg") is not None else None}
        if e["kind"] == "stairs":
            target["direction"] = SWAP_DIR.get(e.get("direction"), "down")
        if e["kind"] == "turn":
            target["turn"] = SWAP_DIR.get(e.get("turn"))
        if e.get("arrow"):
            target["arrow"] = e["arrow"]
        plan.append(target)
        prev_steps_way_in = e.get("steps_since_prev")
    plan.append({"kind": "start", "label": "start", "side": None, "steps_expected": prev_steps_way_in,
                 "embedding": start_embedding, "heading_deg": None})
    return plan


def describe_target(tg: dict, lang: str = "en") -> str:
    """'stairs on your left, going down' / 'room 204 on your right' / 'turn right' / 'the sign Sortie'."""
    fr = lang[:2] == "fr"
    side = side_words(tg.get("side"), lang) if tg.get("side") not in (None, "centre") else ""
    k = tg["kind"]
    if k == "stairs":
        d = tg.get("direction") or "down"
        sd = f" {side}" if side else ""
        return ("l'escalier" + sd + (", en descendant" if d == "down" else ", en montant")) if fr else \
               ("stairs" + sd + (", going down" if d == "down" else ", going up"))
    elif k == "turn":
        d = tg.get("turn") or "left"
        return ("tournez à " + ("gauche" if d == "left" else "droite")) if fr else f"turn {d}"
    elif k == "door":
        what = tg["label"].replace("room", "salle") if fr else tg["label"]
    elif k == "sign":
        what = (f"le panneau {tg['label']}" if fr else f"the sign {tg['label']}")
    elif k == "lift":
        what = "l'ascenseur" if fr else "the lift"
    elif k == "start":
        return "le point de départ" if fr else "the start"
    else:
        what = tg["label"]
    return f"{what} {side}".strip()


def steps_words(n: int | None, lang: str = "en") -> str:
    if not n or n <= 0:
        return ""
    return (f", dans environ {n} pas" if lang[:2] == "fr" else f", in about {n} steps")


def matches_observation(tg: dict, obs: dict) -> bool:
    """Does the live observation show this landmark? (text / stairs / lift)"""
    k = tg["kind"]
    if k == "stairs":
        return bool((obs.get("stairs") or {}).get("seen"))
    if k == "lift":
        return bool((obs.get("lift") or {}).get("seen"))
    if k == "sign":
        label = tg["label"].lower()
        core = "".join(ch for ch in label if ch.isalnum())
        for s in obs.get("signs", []):
            txt = "".join(ch for ch in s["text"].lower() if ch.isalnum())
            if core and txt and (core in txt or txt in core) and min(len(core), len(txt)) >= 3:
                return True
        return False
    if k == "door":
        want = "".join(ch for ch in tg["label"] if ch.isdigit())
        return any("".join(ch for ch in d.get("label", "") if ch.isdigit()) == want and want
                   for d in obs.get("doors", []))
    return False


class ReturnTrip:
    """Walks the reversed plan, confirming each landmark before announcing the next."""

    def __init__(self, plan: list[dict], lang: str = "en", match_sim: float = config.MATCH_SIM):
        self.plan = plan
        self.lang = lang
        self.match_sim = match_sim
        self.i = 0
        self.active = bool(plan)
        self.done = False
        self.leg_start_steps: int | None = None
        self.last_spoken_t = 0.0
        self.last_not_found_t = -1e9

    @property
    def target(self) -> dict | None:
        return self.plan[self.i] if self.active and self.i < len(self.plan) else None

    def _next_line(self) -> str:
        tg = self.target
        return t("back_next", self.lang, steps=steps_words(tg.get("steps_expected"), self.lang),
                 what=describe_target(tg, self.lang))

    def start(self, now: float, steps: int | None = None) -> list[str]:
        self.leg_start_steps = steps
        self.last_spoken_t = now
        if not self.active:
            return [t("back_none", self.lang)]
        n = len(self.plan) - 1
        return [t("back_start", self.lang, n=n) + " " + self._next_line()]

    def _confirm(self, now: float, steps: int | None) -> list[str]:
        tg = self.target
        out = []
        if tg["kind"] != "start":
            what = describe_target(tg, self.lang)
            out.append(t("back_confirmed", self.lang, what=what[0].upper() + what[1:]))
        self.i += 1
        self.leg_start_steps = steps
        if self.i >= len(self.plan) or tg["kind"] == "start":
            self.active, self.done = False, True
            out.append(t("back_done", self.lang))
            return [" ".join(out)]
        nxt = self.target
        if nxt["kind"] == "start" and nxt.get("steps_expected") is None and nxt.get("embedding") is None:
            # No way to confirm the start point: say so honestly and finish.
            self.active, self.done = False, True
            out.append("C'était le dernier repère. Le départ est juste après." if self.lang[:2] == "fr"
                       else "That was the last landmark. The start is just beyond it.")
            return [" ".join(out)]
        out.append(self._next_line())
        self.last_spoken_t = now
        return [" ".join(out)]

    def update(self, obs: dict | None, embedding, steps: int | None, now: float,
               turn: str | None = None) -> list[str]:
        """Feed one observation (and/or a turn event). Returns lines to speak."""
        if not self.active:
            return []
        tg = self.target
        walked = (steps - self.leg_start_steps) if (steps is not None and self.leg_start_steps is not None) else None
        exp = tg.get("steps_expected")
        hit = False
        if tg["kind"] == "turn":
            hit = turn == tg.get("turn") or (walked is not None and exp is not None and walked >= exp)
        elif tg["kind"] == "start":
            hit = (walked is not None and exp is not None and walked >= exp) or \
                  (embedding is not None and cosine(embedding, tg.get("embedding")) >= self.match_sim)
        else:
            hit = bool(obs) and matches_observation(tg, obs)
            if not hit and embedding is not None and tg.get("embedding") is not None:
                # Only trust the picture once we are roughly the right distance along.
                near = walked is None or exp is None or walked >= 0.5 * exp
                hit = near and cosine(embedding, tg["embedding"]) >= self.match_sim
        if not hit and obs and self.i + 1 < len(self.plan) and self.plan[self.i + 1]["kind"] not in ("start", "turn") \
                and matches_observation(self.plan[self.i + 1], obs):
            self.i += 1           # we passed one without seeing it: skip ahead
            hit = True
        if hit:
            return self._confirm(now, steps)
        # Signs and door plates usually face one way: on the way back they may be
        # invisible. Once well past the expected distance, move on (and say so).
        if tg["kind"] in ("sign", "door", "lift") and walked is not None and exp is not None and walked >= 1.2 * exp + 4:
            return self.skip(now, steps, passed=True)
        if walked is not None and exp is not None and walked > 1.6 * exp + 6 and now - self.last_not_found_t > 15:
            self.last_not_found_t = now
            self.last_spoken_t = now
            return [t("back_not_found", self.lang, what=describe_target(tg, self.lang))]
        return []

    def skip(self, now: float, steps: int | None = None, passed: bool = False) -> list[str]:
        """Move to the next target without confirming this one (user said 'skip', or walked past it)."""
        if not self.active:
            return []
        tg = self.target
        what = describe_target(tg, self.lang)
        self.i += 1
        self.leg_start_steps = steps
        self.last_spoken_t = now
        pre = (f"Nous devrions avoir passé {what}." if self.lang[:2] == "fr" else f"We should have passed {what}.") \
            if passed else ""
        if self.i >= len(self.plan):
            self.active, self.done = False, True
            return [(pre + " " + t("back_done", self.lang)).strip()]
        return [(pre + " " + self._next_line()).strip()]

    def tick(self, now: float) -> list[str]:
        """Silence guard for the return trip."""
        if not self.active or now - self.last_spoken_t < config.SILENCE_MAX_S:
            return []
        self.last_spoken_t = now
        return [t("back_next", self.lang, steps="", what=describe_target(self.target, self.lang))]


# --------------------------------------------------------------------------
# Frame embeddings
# --------------------------------------------------------------------------
class TinyEmbedder:
    """No-model embedding: 16x12 grayscale layout + 24-bin hue histogram (216 floats).

    Good enough to recognise 'the same spot, same direction' in a corridor; CLIP is better.
    """
    dim = 216

    def __call__(self, jpeg: bytes) -> list[float]:
        from PIL import Image
        img = Image.open(io.BytesIO(jpeg)).convert("RGB")
        g = np.asarray(img.convert("L").resize((16, 12)), dtype=np.float32).ravel()
        g = (g - g.mean()) / (g.std() + 1e-6)
        hsv = np.asarray(img.resize((64, 48)).convert("HSV"), dtype=np.float32)
        hist, _ = np.histogram(hsv[..., 0], bins=24, range=(0, 255), weights=hsv[..., 1] / 255.0)
        hist = hist / (np.linalg.norm(hist) + 1e-6) * 4.0
        v = np.concatenate([g / math.sqrt(g.size), hist]).astype(np.float32)
        return (v / (np.linalg.norm(v) + 1e-6)).tolist()


class ClipEmbedder:
    """CLIP image features (512 floats), lazily imported."""

    def __init__(self, model: str = config.CLIP_MODEL):
        try:
            import torch
            from transformers import CLIPModel, CLIPProcessor
        except ImportError as e:
            raise config.missing_dep("transformers / torch") from e
        src = model if Path(model).exists() else config.CLIP_MODEL_HUB_ID
        self.torch = torch
        self.model = CLIPModel.from_pretrained(src).eval()
        self.proc = CLIPProcessor.from_pretrained(src)

    def __call__(self, jpeg: bytes) -> list[float]:
        from PIL import Image
        img = Image.open(io.BytesIO(jpeg)).convert("RGB")
        with self.torch.no_grad():
            out = self.model.get_image_features(**self.proc(images=img, return_tensors="pt"))
        # transformers < 5 returns the projected embedding tensor; >= 5 returns an output
        # object whose pooler_output is the projected embedding.
        f = out if self.torch.is_tensor(out) else out.pooler_output
        f = f[0]
        f = f / f.norm()
        return f.tolist()


def make_embedder(kind: str = config.EMBEDDER):
    if kind == "tiny" or config.DEMO_MODE:
        return TinyEmbedder()
    try:
        return ClipEmbedder()
    except Exception:
        if kind == "clip":
            raise
        return TinyEmbedder()


def save_route(log: LandmarkLog, directory: Path | None = None) -> Path:
    """Only when the user asks ('save this route'). Labels, headings, steps, embeddings; never frames."""
    directory = Path(directory or (config.ROOT / "routes"))
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / time.strftime("route-%Y%m%d-%H%M%S.json")
    path.write_text(json.dumps({"saved": time.time(), "landmarks": log.public()}, ensure_ascii=False))
    return path


if __name__ == "__main__":
    log = LandmarkLog()
    log.start(steps=0, heading=90)
    log.add("sign", "Salles 200-220", side="centre", heading=90, steps=10, arrow="ahead")
    log.add("stairs", "stairs up", side="left", heading=90, steps=24, direction="up")
    log.add("turn", "turn right", heading=180, steps=40, turn="right")
    log.add("door", "room 204", side="right", heading=180, steps=52)
    print(json.dumps(log.public(), indent=1)[:600])
    trip = ReturnTrip(reverse_route(log.entries))
    print(trip.start(0.0, steps=52))
    print(trip.update(None, None, 64, 5.0, turn="left"))
    print(trip.update({"stairs": {"seen": True}, "signs": [], "doors": []}, None, 80, 10.0))
    print(trip.update({"signs": [{"text": "Salles 200-220"}], "doors": []}, None, 94, 15.0))
    print(trip.update(None, None, 104, 20.0))
