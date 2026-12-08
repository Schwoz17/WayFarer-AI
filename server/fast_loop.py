"""Fast loop (safety): YOLO + Depth Anything V2 Small + walking corridor + tracker.

Runs on every frame (~8-10 fps) and turns what it sees into alert events
{kind, side, urgency, key, approaching}. It never waits on OCR, the slow loop
or the language model.

Pure logic (no models, no I/O) is at the top and fully unit-tested:
  side_of, corridor_bounds, corridor_overlap, is_head_level, depth_hazards,
  box_closeness, IoUTracker, hazards_from_frame.

How "near" is decided without metric depth
-------------------------------------------
Depth Anything gives *relative* inverse depth (disparity: bigger = closer) with an
unknown scale. A chest-mounted camera always sees the floor about 1-1.5 m ahead
in the bottom rows of the frame, so that floor patch is used as a per-frame
reference: anything in the walking corridor whose disparity is at least
DEPTH_NEAR_RATIO x the floor reference is about as close as that floor, i.e.
within roughly 1.5 m. This is scale-free and needs no calibration.
"""
from __future__ import annotations

import io
import math
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from . import config

# COCO classes we care about (YOLO default weights).
PEOPLE = {"person"}
VEHICLES = {"car", "bus", "truck", "motorcycle", "bicycle", "train"}
ANIMALS = {"dog", "horse", "cow", "cat"}
MOVERS = PEOPLE | VEHICLES | ANIMALS
OBSTACLES = {"chair", "bench", "dining table", "potted plant", "fire hydrant", "suitcase",
             "couch", "bed", "toilet", "refrigerator", "parking meter", "stop sign",
             "backpack", "handbag", "umbrella", "tv", "bicycle", "motorcycle", "sink", "oven"}
HANGING = {"backpack", "handbag", "umbrella", "tv", "potted plant", "kite", "clock", "traffic light"}
RELEVANT = MOVERS | OBSTACLES | HANGING


# --------------------------------------------------------------------------
# Pure geometry
# --------------------------------------------------------------------------
def side_of(cx: float, w: float) -> str:
    """Thirds of the frame: left / centre / right."""
    if cx < w / 3:
        return "left"
    if cx > 2 * w / 3:
        return "right"
    return "centre"


def corridor_bounds(w: float, frac: float = config.CORRIDOR_FRAC) -> tuple[float, float]:
    """The walking corridor: the centre `frac` of the frame width, full height."""
    half = w * frac / 2
    return w / 2 - half, w / 2 + half


def corridor_overlap(box, w: float, frac: float = config.CORRIDOR_FRAC) -> float:
    """Share of the corridor width covered by the box (0..1)."""
    x0, x1 = corridor_bounds(w, frac)
    inter = max(0.0, min(box[2], x1) - max(box[0], x0))
    return inter / max(1e-6, x1 - x0)


def in_corridor(box, w: float, frac: float = config.CORRIDOR_FRAC, min_overlap: float = 0.15) -> bool:
    return corridor_overlap(box, w, frac) >= min_overlap


def is_head_level(box, h: float, band: float = config.HEAD_BAND_FRAC) -> bool:
    """Object hangs in the head band and does not reach the floor (a cane misses it)."""
    x1, y1, x2, y2 = box
    return y1 < band * h and y2 < (band + 0.30) * h


def box_iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def box_area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


# --------------------------------------------------------------------------
# Pure depth logic (numpy only)
# --------------------------------------------------------------------------
def floor_reference(disp: np.ndarray, corridor_frac: float = config.CORRIDOR_FRAC,
                    floor_frac: float = config.FLOOR_BAND_FRAC) -> float:
    """Median disparity of the floor patch at the bottom of the corridor."""
    h, w = disp.shape
    x0, x1 = (int(round(v)) for v in corridor_bounds(w, corridor_frac))
    y0 = int(h * (1 - floor_frac))
    patch = disp[y0:, x0:x1]
    return float(np.median(patch)) if patch.size else 0.0


def depth_hazards(disp: np.ndarray, corridor_frac: float = config.CORRIDOR_FRAC,
                  head_frac: float = config.HEAD_BAND_FRAC, floor_frac: float = config.FLOOR_BAND_FRAC,
                  near_ratio: float = config.DEPTH_NEAR_RATIO, mid_cover: float = config.DEPTH_MIN_COVER,
                  head_cover: float = config.HEAD_MIN_COVER) -> list[dict]:
    """Check the walking corridor of a disparity map for anything as close as the floor reference.

    Returns events {kind: "head"|"obstacle", side: "centre", cover, ratio}.
    The head band (top rows) catches things a cane misses; the mid band catches
    walls, poles, doors and anything YOLO has no class for.
    """
    if disp is None or disp.ndim != 2 or disp.size == 0:
        return []
    disp = disp.astype(np.float32)
    ref = floor_reference(disp, corridor_frac, floor_frac)
    if not math.isfinite(ref) or ref <= 1e-6:
        return []
    h, w = disp.shape
    x0, x1 = (int(round(v)) for v in corridor_bounds(w, corridor_frac))
    near = disp[:, x0:x1] / ref >= near_ratio
    out = []
    head_rows = near[: max(1, int(h * head_frac))]
    # Mid band stops well above the floor band, so the floor itself never triggers.
    mid_rows = near[int(h * head_frac): max(int(h * head_frac) + 1, int(h * (1 - floor_frac - 0.13)))]
    hc = float(head_rows.mean()) if head_rows.size else 0.0
    mc = float(mid_rows.mean()) if mid_rows.size else 0.0
    if hc >= head_cover:
        out.append({"kind": "head", "side": "centre", "cover": hc, "key": "depth_head",
                    "urgency": 3, "approaching": False})
    if mc >= mid_cover:
        out.append({"kind": "obstacle", "side": "centre", "cover": mc, "key": "depth_mid",
                    "urgency": 2, "approaching": False})
    return out


def box_closeness(disp: np.ndarray | None, box, frame_w: float, frame_h: float,
                  ref: float | None = None) -> float | None:
    """Median disparity in the inner half of a box divided by the floor reference.

    >= DEPTH_NEAR_RATIO means "about as close as the floor 1-1.5 m ahead". None if no depth.
    """
    if disp is None:
        return None
    h, w = disp.shape
    sx, sy = w / frame_w, h / frame_h
    x1, y1, x2, y2 = box
    cx0, cx1 = x1 + (x2 - x1) * 0.25, x2 - (x2 - x1) * 0.25
    cy0, cy1 = y1 + (y2 - y1) * 0.25, y2 - (y2 - y1) * 0.25
    a, b = int(cx0 * sx), max(int(cx0 * sx) + 1, int(cx1 * sx))
    c, d = int(cy0 * sy), max(int(cy0 * sy) + 1, int(cy1 * sy))
    patch = disp[max(0, c):min(h, d), max(0, a):min(w, b)]
    if patch.size == 0:
        return None
    ref = floor_reference(disp) if ref is None else ref
    if ref <= 1e-6:
        return None
    return float(np.median(patch)) / ref


# --------------------------------------------------------------------------
# Pure tracker: greedy IoU matching + box-growth rate
# --------------------------------------------------------------------------
@dataclass
class Track:
    id: int
    cls: str
    box: tuple
    last_t: float
    hist: deque = field(default_factory=lambda: deque(maxlen=20))   # (t, area, cx)

    def growth_rate(self, window: float = 1.0) -> float:
        """Log-area growth per second over the last `window` seconds (0 if too little data)."""
        if len(self.hist) < 3:
            return 0.0
        t_now, a_now, _ = self.hist[-1]
        old = None
        for t, a, _ in self.hist:
            if t_now - t <= window:
                old = (t, a)
                break
        if old is None:
            return 0.0
        dt = t_now - old[0]
        if dt < 0.3 or old[1] <= 0 or a_now <= 0:
            return 0.0
        return math.log(a_now / old[1]) / dt

    def approaching(self, threshold: float = config.APPROACH_GROWTH) -> bool:
        return self.growth_rate() >= threshold


class IoUTracker:
    def __init__(self, iou_thresh: float = config.TRACK_IOU, max_age: float = config.TRACK_MAX_AGE):
        self.iou_thresh = iou_thresh
        self.max_age = max_age
        self.tracks: dict[int, Track] = {}
        self._next = 1

    def update(self, dets: list[dict], t: float) -> list[tuple[dict, Track]]:
        """Match detections to tracks; returns (detection, track) pairs for this frame."""
        pairs = sorted(((box_iou(d["box"], tr.box), i, tid)
                        for i, d in enumerate(dets)
                        for tid, tr in self.tracks.items() if tr.cls == d["cls"]), reverse=True)
        used_d, used_t, out = set(), set(), {}
        for iou, i, tid in pairs:
            if iou < self.iou_thresh or i in used_d or tid in used_t:
                continue
            used_d.add(i)
            used_t.add(tid)
            out[i] = self.tracks[tid]
        for i, d in enumerate(dets):
            tr = out.get(i)
            if tr is None:
                tr = Track(self._next, d["cls"], tuple(d["box"]), t)
                self.tracks[tr.id] = tr
                self._next += 1
                out[i] = tr
            tr.box, tr.last_t = tuple(d["box"]), t
            b = d["box"]
            tr.hist.append((t, box_area(b), (b[0] + b[2]) / 2))
        for tid in [k for k, tr in self.tracks.items() if t - tr.last_t > self.max_age]:
            del self.tracks[tid]
        return [(dets[i], out[i]) for i in range(len(dets))]


# --------------------------------------------------------------------------
# Pure hazard decision
# --------------------------------------------------------------------------
def hazards_from_frame(matched: list[tuple[dict, Track]], disp: np.ndarray | None,
                       w: float, h: float) -> list[dict]:
    """Turn tracked detections (+ optional disparity map) into alert events.

    Event: {kind, side, urgency (1-3), key (for cooldown), approaching}.
    """
    events: list[dict] = []
    ref = floor_reference(disp) if disp is not None else None
    corridor_obstacle = False
    for det, tr in matched:
        cls, box = det["cls"], det["box"]
        if cls not in RELEVANT:
            continue
        cx = (box[0] + box[2]) / 2
        side = side_of(cx, w)
        corr = in_corridor(box, w)
        near_corr = corridor_overlap(box, w, frac=0.6) > 0.1    # wider zone for things moving in
        height = (box[3] - box[1]) / h
        close = box_closeness(disp, box, w, h, ref) if disp is not None else None
        near = height >= config.BOX_NEAR_HEIGHT or (close is not None and close >= config.DEPTH_NEAR_RATIO)
        approaching = cls in MOVERS and tr.approaching()
        key = f"trk{tr.id}"

        if cls in HANGING and corr and is_head_level(box, h):
            events.append({"kind": "head", "label": cls, "side": side, "urgency": 3, "key": key,
                           "approaching": False})
            corridor_obstacle = True
        elif cls in VEHICLES and approaching:
            events.append({"kind": cls, "side": side, "urgency": 3 if (corr or near) else 2,
                           "key": key, "approaching": True})
        elif cls in (PEOPLE | ANIMALS) and approaching and near_corr:
            events.append({"kind": cls, "side": side, "urgency": 3 if near and corr else 2,
                           "key": key, "approaching": True})
        elif corr and near:
            events.append({"kind": cls, "side": side,
                           "urgency": 1 if cls in PEOPLE else 2, "key": key, "approaching": False})
            corridor_obstacle = True
    if disp is not None:
        for ev in depth_hazards(disp):
            if ev["kind"] == "obstacle" and corridor_obstacle:
                continue    # already announced by name
            if ev["kind"] == "head" and any(e["kind"] == "head" for e in events):
                continue
            events.append(ev)
    events.sort(key=lambda e: -e["urgency"])
    return events


# --------------------------------------------------------------------------
# Models (lazy imports)
# --------------------------------------------------------------------------
def decode_jpeg(jpeg: bytes):
    from PIL import Image
    return Image.open(io.BytesIO(jpeg)).convert("RGB")


class Detector:
    """Ultralytics YOLO, lazily imported."""

    def __init__(self, weights: str = config.YOLO_WEIGHTS):
        try:
            from ultralytics import YOLO
        except ImportError as e:
            raise config.missing_dep("ultralytics") from e
        from pathlib import Path
        if not Path(weights).exists():
            raise RuntimeError(f"YOLO weights not found at {weights}. Run: python scripts/download_models.py")
        self.model = YOLO(weights)

    def __call__(self, img) -> list[dict]:
        res = self.model.predict(img, imgsz=config.YOLO_IMGSZ, conf=config.YOLO_CONF, verbose=False)[0]
        names = res.names
        out = []
        for b in res.boxes:
            cls = names[int(b.cls[0])]
            if cls in RELEVANT:
                out.append({"cls": cls, "conf": float(b.conf[0]),
                            "box": tuple(float(v) for v in b.xyxy[0].tolist())})
        return out


class DepthEstimator:
    """Depth Anything V2 Small through transformers, lazily imported. Returns a disparity map."""

    def __init__(self, model: str = config.DEPTH_MODEL):
        try:
            import torch  # noqa: F401  (checked here for a clear error)
            from transformers import pipeline
        except ImportError as e:
            raise config.missing_dep("transformers / torch") from e
        from pathlib import Path
        src = model if Path(model).exists() else config.DEPTH_MODEL_HUB_ID
        device = 0 if _cuda() else -1
        self.pipe = pipeline("depth-estimation", model=src, device=device)

    def __call__(self, img) -> np.ndarray:
        w, h = img.size
        if w > config.DEPTH_INPUT_W:
            img = img.resize((config.DEPTH_INPUT_W, int(h * config.DEPTH_INPUT_W / w)))
        out = self.pipe(img)
        d = out["predicted_depth"]
        d = d.squeeze().detach().cpu().numpy() if hasattr(d, "detach") else np.asarray(d)
        return d.astype(np.float32)


def _cuda() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:
        return False


class FakeModels:
    """DEMO_MODE: a scripted 30 s loop of hazards, no models. Returns (dets, disp)."""

    def __init__(self, period: float = 30.0):
        self.period = period
        self.t0 = time.time()

    def __call__(self, w: int, h: int, t: float | None = None):
        p = ((t or time.time()) - self.t0) % self.period
        dets: list[dict] = []
        if 3 <= p < 5.5:      # person walking towards us from the left
            k = (p - 3) / 2.5
            s = 0.15 + 0.35 * k
            dets.append({"cls": "person", "conf": 0.9,
                         "box": (w * (0.25 - s / 3), h * (0.5 - s), w * (0.25 + s / 2), h * 0.95)})
        elif 10 <= p < 12:    # chair right in the walking path
            dets.append({"cls": "chair", "conf": 0.8, "box": (w * 0.38, h * 0.35, w * 0.62, h * 0.98)})
        elif 17 <= p < 18.5:  # bag hanging at head height
            dets.append({"cls": "backpack", "conf": 0.7, "box": (w * 0.42, 0, w * 0.58, h * 0.22)})
        elif 23 <= p < 25:    # car approaching on the right
            k = (p - 23) / 2
            s = 0.10 + 0.25 * k
            dets.append({"cls": "car", "conf": 0.9,
                         "box": (w * (0.8 - s), h * (0.55 - s / 2), w * 0.98, h * (0.6 + s / 2))})
        return dets, None


class FastLoop:
    """Per-session fast loop: models are shared, the tracker is per session."""

    _shared: dict = {}

    def __init__(self, demo: bool = config.DEMO_MODE):
        self.demo = demo
        self.tracker = IoUTracker()
        self.n = 0
        self.last_disp = None
        self.fake = FakeModels() if demo else None
        self.last_seen: list[dict] = []     # for "what's in front of me?"
        self.last_seen_t = 0.0

    @classmethod
    def load_models(cls) -> None:
        """Load YOLO + depth once (slow). Depth is optional: YOLO alone still gives alerts."""
        if "det" not in cls._shared:
            cls._shared["det"] = Detector()
        if "depth" not in cls._shared:
            try:
                cls._shared["depth"] = DepthEstimator()
            except Exception as e:     # keep going with YOLO only
                cls._shared["depth"] = None
                cls._shared["depth_error"] = str(e)

    @classmethod
    def models_status(cls) -> str:
        if "det" not in cls._shared:
            return "fast loop not loaded"
        return "YOLO" + (" + depth" if cls._shared.get("depth") else " (no depth)")

    def process(self, jpeg: bytes, t: float | None = None) -> list[dict]:
        """Run on one frame. Synchronous: call it in a worker thread."""
        t = time.time() if t is None else t
        self.n += 1
        if self.demo:
            dets, disp = self.fake(640, 480, t)
            w, h = 640, 480
        else:
            self.load_models()
            img = decode_jpeg(jpeg)
            w, h = img.size
            dets = self._shared["det"](img)
            depth = self._shared.get("depth")
            if depth is not None and self.n % max(1, config.DEPTH_EVERY_N) == 0:
                self.last_disp = depth(img)
            disp = self.last_disp
        matched = self.tracker.update(dets, t)
        self.last_seen = [{"cls": d["cls"], "side": side_of((d["box"][0] + d["box"][2]) / 2, w),
                           "height": (d["box"][3] - d["box"][1]) / h} for d in dets]
        self.last_seen_t = t
        return hazards_from_frame(matched, disp, w, h)


if __name__ == "__main__":
    # Demo: synthetic disparity map with a head-level object, then a fake approaching person.
    h, w = 120, 160
    yy = np.linspace(0.2, 1.0, h)[:, None] * np.ones((1, w))   # floor gets closer towards the bottom
    disp = yy.astype(np.float32).copy()
    disp[0:25, 70:90] = 1.2                                      # something hanging at head height
    print("depth hazards:", depth_hazards(disp))
    fl = FastLoop(demo=True)
    fl.fake.t0 = time.time() - 3.0
    for i in range(20):
        ev = fl.process(b"", t=time.time() + i * 0.125)
        if ev:
            print(f"frame {i}: {ev}")
