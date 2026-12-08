"""Download every model once, with internet, so the demo runs fully offline.

    python scripts/download_models.py                 # everything
    python scripts/download_models.py --only yolo depth
    python scripts/download_models.py --piper en_US-lessac-medium   # optional server voice

Then, separately:  ollama pull gemma3:4b

Everything goes under models/ (git-ignored). Each step is independent: one
failure does not stop the others, and a summary is printed at the end.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["OFFLINE"] = "0"          # this script is the one place allowed online
os.environ.pop("HF_HUB_OFFLINE", None)
os.environ.pop("TRANSFORMERS_OFFLINE", None)

from server import config  # noqa: E402

M = config.MODELS_DIR
os.environ.setdefault("HF_HOME", str(M / "hf"))

YOLO_URL = "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11n.pt"
PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


def _fetch(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(dest)


def yolo() -> str:
    dest = Path(config.YOLO_WEIGHTS)
    if dest.exists():
        return f"already there: {dest}"
    try:
        _fetch(YOLO_URL, dest)
    except Exception:
        from ultralytics import YOLO      # fallback: let ultralytics fetch it
        cwd = os.getcwd()
        os.chdir(dest.parent)
        try:
            YOLO(dest.name)
        finally:
            os.chdir(cwd)
    from ultralytics import YOLO
    YOLO(str(dest))                        # load once to check the file
    return str(dest)


def depth() -> str:
    from huggingface_hub import snapshot_download
    p = snapshot_download(config.DEPTH_MODEL_HUB_ID, local_dir=config.DEPTH_MODEL)
    from transformers import pipeline
    pipeline("depth-estimation", model=p)  # load once to check
    return p


def clip() -> str:
    from huggingface_hub import snapshot_download
    p = snapshot_download(config.CLIP_MODEL_HUB_ID, local_dir=config.CLIP_MODEL,
                          allow_patterns=["*.json", "*.txt", "*.safetensors", "merges.txt", "vocab.*"])
    from transformers import CLIPModel, CLIPProcessor
    CLIPModel.from_pretrained(p)
    CLIPProcessor.from_pretrained(p)
    return p


def ocr() -> str:
    import easyocr
    config.EASYOCR_DIR.mkdir(parents=True, exist_ok=True)
    groups = [[x.strip() for x in g.split(",") if x.strip()] for g in config.OCR_LANGS.split(";") if g.strip()]
    for langs in groups:
        easyocr.Reader(langs, gpu=False, model_storage_directory=str(config.EASYOCR_DIR),
                       download_enabled=True, verbose=False)
    return f"{config.EASYOCR_DIR} ({config.OCR_LANGS})"


def whisper() -> str:
    from faster_whisper import WhisperModel
    config.WHISPER_DIR.mkdir(parents=True, exist_ok=True)
    WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8", download_root=str(config.WHISPER_DIR))
    # Silero VAD ships inside the faster-whisper package: nothing more to download.
    return f"{config.WHISPER_DIR} ({config.WHISPER_MODEL})"


def piper(voice: str) -> str:
    # e.g. en_US-lessac-medium -> en/en_US/lessac/medium/en_US-lessac-medium.onnx
    lang_region, name, quality = voice.split("-")
    lang = lang_region.split("_")[0]
    base = f"{PIPER_BASE}/{lang}/{lang_region}/{name}/{quality}/{voice}"
    dest = M / "piper" / f"{voice}.onnx"
    _fetch(base + ".onnx", dest)
    _fetch(base + ".onnx.json", dest.with_suffix(".onnx.json"))
    return f"{dest}  (set PIPER_VOICE={dest})"


def ollama() -> str:
    exe = shutil.which("ollama")
    if not exe:
        raise RuntimeError("Ollama is not installed. Get it from https://ollama.com/download, then run: "
                           f"ollama pull {config.OLLAMA_MODEL}")
    subprocess.run([exe, "pull", config.OLLAMA_MODEL], check=True)
    return config.OLLAMA_MODEL


STEPS = {"yolo": yolo, "depth": depth, "clip": clip, "ocr": ocr, "whisper": whisper}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", choices=list(STEPS) + ["ollama"], help="run only these steps")
    ap.add_argument("--piper", metavar="VOICE", help="also download a Piper voice, e.g. en_US-lessac-medium")
    ap.add_argument("--ollama", action="store_true", help=f"also run: ollama pull {config.OLLAMA_MODEL}")
    args = ap.parse_args()
    M.mkdir(parents=True, exist_ok=True)
    todo = {k: STEPS[k] for k in (args.only or STEPS) if k in STEPS}
    if args.piper:
        todo["piper"] = lambda: piper(args.piper)
    if args.ollama or (args.only and "ollama" in args.only):
        todo["ollama"] = ollama
    results = {}
    for name, fn in todo.items():
        print(f"\n=== {name} ===", flush=True)
        t0 = time.time()
        try:
            results[name] = ("OK", fn(), time.time() - t0)
        except ImportError as e:
            results[name] = ("MISSING PACKAGE", f"{e}. Run: pip install -r requirements-ml.txt", 0)
        except Exception as e:
            traceback.print_exc()
            results[name] = ("FAILED", str(e)[:300], 0)
    print("\n=== summary ===")
    for name, (status, info, dt) in results.items():
        print(f"{name:8} {status:16} {info}" + (f"  [{dt:.0f}s]" if dt else ""))
    if "ollama" not in todo:
        print(f"\nNext: ollama pull {config.OLLAMA_MODEL}")
    if any(s != "OK" for s, _, _ in results.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
