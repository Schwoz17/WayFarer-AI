"""Wayfarer AI configuration: thresholds, model paths, languages.

Every value can be overridden with an environment variable of the same name,
e.g. `set DEPTH_NEAR_RATIO=0.95` (Windows) or `DEPTH_NEAR_RATIO=0.95 python -m server.main`.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = Path(os.environ.get("MODELS_DIR", ROOT / "models"))
CERT_DIR = Path(os.environ.get("CERT_DIR", ROOT / "certs"))
CLIENT_DIR = ROOT / "client"
EVAL_LOG = Path(os.environ.get("EVAL_LOG", ROOT / "tests" / "eval_log.csv"))


def _env_bool(name: str, default: bool = False) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


# --- Run mode -------------------------------------------------------------
DEMO_MODE = _env_bool("DEMO_MODE")          # no ML models: fake detections, OCR, STT
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = _env_int("PORT", 8443)
USER_LANG = os.environ.get("USER_LANG", "en")  # default spoken language
LOG_EVENTS = _env_bool("LOG_EVENTS", True)    # write tests/eval_log.csv

# Keep Hugging Face / transformers fully offline at run time (weights are
# downloaded once by scripts/download_models.py).
OFFLINE = _env_bool("OFFLINE", True)

# --- Fast loop (safety) -----------------------------------------------------
YOLO_WEIGHTS = os.environ.get("YOLO_WEIGHTS", str(MODELS_DIR / "yolo11n.pt"))
YOLO_CONF = _env_float("YOLO_CONF", 0.35)
YOLO_IMGSZ = _env_int("YOLO_IMGSZ", 416)
DEPTH_MODEL = os.environ.get("DEPTH_MODEL", str(MODELS_DIR / "depth-anything-v2-small"))
DEPTH_MODEL_HUB_ID = "depth-anything/Depth-Anything-V2-Small-hf"
DEPTH_EVERY_N = _env_int("DEPTH_EVERY_N", 1)       # run depth on every Nth frame
DEPTH_INPUT_W = _env_int("DEPTH_INPUT_W", 320)       # downscale before depth

CORRIDOR_FRAC = _env_float("CORRIDOR_FRAC", 1 / 3)  # centre third of the frame
HEAD_BAND_FRAC = _env_float("HEAD_BAND_FRAC", 0.30)  # top 30% of the frame = head level
FLOOR_BAND_FRAC = _env_float("FLOOR_BAND_FRAC", 0.12)  # bottom rows = floor ~1-1.5 m ahead
# An object is "near" when its relative disparity is at least this fraction of
# the floor reference at the bottom of the frame (i.e. about as close as the floor
# 1-1.5 m ahead of a chest-mounted camera).
DEPTH_NEAR_RATIO = _env_float("DEPTH_NEAR_RATIO", 0.90)
DEPTH_MIN_COVER = _env_float("DEPTH_MIN_COVER", 0.15)      # share of mid band that must be near
HEAD_MIN_COVER = _env_float("HEAD_MIN_COVER", 0.08)        # share of head band that must be near
BOX_NEAR_HEIGHT = _env_float("BOX_NEAR_HEIGHT", 0.55)      # box this tall = near even without depth
APPROACH_GROWTH = _env_float("APPROACH_GROWTH", 0.30)      # box area growth per second
TRACK_IOU = _env_float("TRACK_IOU", 0.3)
TRACK_MAX_AGE = _env_float("TRACK_MAX_AGE", 1.0)            # seconds before a lost track is dropped

# --- Alert player -----------------------------------------------------------
ALERT_COOLDOWN_S = _env_float("ALERT_COOLDOWN_S", 3.0)     # one alert per object per 3 s
STATIONARY_AFTER_S = _env_float("STATIONARY_AFTER_S", 4.0)  # no steps for this long = stationary

# --- Slow loop (understanding) ---------------------------------------------
SLOW_PERIOD_S = _env_float("SLOW_PERIOD_S", 2.5)
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "gemma3:4b")
OLLAMA_TIMEOUT_S = _env_float("OLLAMA_TIMEOUT_S", 20.0)
USE_VLM = _env_bool("USE_VLM", True)
# EasyOCR language groups, separated by ';'. Each group is one Reader.
# (EasyOCR cannot mix e.g. Arabic and Chinese in one reader.)
OCR_LANGS = os.environ.get("OCR_LANGS", "en,fr;ar,en")
OCR_MIN_CONF = _env_float("OCR_MIN_CONF", 0.35)
OCR_GPU = _env_bool("OCR_GPU", False)
EASYOCR_DIR = MODELS_DIR / "easyocr"

# --- Voice -----------------------------------------------------------------
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")
WHISPER_DIR = MODELS_DIR / "faster-whisper"
WHISPER_DEVICE = os.environ.get("WHISPER_DEVICE", "cpu")
WHISPER_COMPUTE = os.environ.get("WHISPER_COMPUTE", "int8")
PIPER_VOICE = os.environ.get("PIPER_VOICE", "")  # path to a .onnx voice; empty = phone TTS

# --- Navigator -------------------------------------------------------------
SILENCE_MAX_S = _env_float("SILENCE_MAX_S", 5.0)   # never silent longer than this while navigating
REPEAT_MIN_S = _env_float("REPEAT_MIN_S", 6.0)     # don't repeat the same instruction sooner
UNSURE_AFTER_S = _env_float("UNSURE_AFTER_S", 15.0)  # no useful observation for this long -> stop & scan
ARRIVE_M = _env_float("ARRIVE_M", 2.0)             # door within this distance = arrived
# Floor the user starts on: "" = unknown (inferred from room numbers, or the user
# says "I'm on floor 1"). The demo walk starts on floor 1.
START_FLOOR = os.environ.get("START_FLOOR", "1" if DEMO_MODE else "")

# --- Outdoor leg (offline OpenStreetMap areas from scripts/download_area.py) --------
MAPS_DIR = Path(os.environ.get("MAPS_DIR", str(ROOT / "maps")))
MAP_SAMPLE = _env_bool("MAP_SAMPLE") or DEMO_MODE     # use the bundled fictional sample map
OFF_ROUTE_M = _env_float("OFF_ROUTE_M", 25.0)        # further than this from the route = re-route
OUT_ARRIVE_M = _env_float("OUT_ARRIVE_M", 15.0)      # within this of the destination = arrived
DEMO_GPS = _env_bool("DEMO_GPS", DEMO_MODE)          # fake GPS walk on the sample map (demo only)
DEMO_WALK_SPEED = _env_float("DEMO_WALK_SPEED", 4.0)  # m/s; real walking is ~1.2, the demo is sped up

# --- Landmarks / return trip -------------------------------------------------
EMBEDDER = os.environ.get("EMBEDDER", "auto")    # auto | clip | tiny
CLIP_MODEL = os.environ.get("CLIP_MODEL", str(MODELS_DIR / "clip-vit-base-patch32"))
CLIP_MODEL_HUB_ID = "openai/clip-vit-base-patch32"
MATCH_SIM = _env_float("MATCH_SIM", 0.82)          # cosine similarity to confirm a landmark


def apply_offline_env() -> None:
    """Stop Hugging Face libraries from touching the network at run time."""
    if OFFLINE:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        os.environ.setdefault("YOLO_OFFLINE", "1")
    os.environ.setdefault("HF_HOME", str(MODELS_DIR / "hf"))


def missing_dep(pkg: str, extra: str = "") -> RuntimeError:
    """Clear error for a heavy ML package that is not installed."""
    msg = (f"Python package '{pkg}' is not installed. Install the ML extras with:\n"
           f"    pip install -r requirements-ml.txt\n"
           f"or run without models:  DEMO_MODE=1 python -m server.main")
    if extra:
        msg += f"\n{extra}"
    return RuntimeError(msg)
