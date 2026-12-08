# Wayfarer AI

Offline, multilingual sighted guide for blind and low-vision users. The phone (chest-mounted, web app in Chrome) streams camera, mic and sensors to a laptop over the laptop's local hotspot. All models run on the laptop. No internet at demo time.

Full spec: `SPEC.md` (read it before starting). Hackathon: AI OpenBuild on Devpost, deadline 11 Dec 2026 05:45 WAT. Solo build, finish today.

## Hard rules
- Must run with no internet. No cloud API calls in the default path. Weights are downloaded once by `scripts/download_models.py`.
- Safety path (fast loop -> alert player) never waits on OCR, the slow loop or the LLM.
- Never say a road is "safe to cross". Report only what is seen.
- Priority: alerts > navigation instructions > answers. Alerts interrupt speech.
- Never silent for more than 5 s while navigating.
- When unsure, say so and ask the user to stop and turn slowly. Never guess a direction.
- Every module runs on its own with a `__main__` demo, and imports of heavy ML packages are lazy with a clear error if missing.
- Log every alert and instruction with a timestamp to `tests/eval_log.csv`.
- No user data stored. Frames are never written to disk.

## Stack
Python 3.11, FastAPI + uvicorn (HTTPS, self-signed cert), one WebSocket.
Fast loop: Ultralytics YOLO (nano) + Depth Anything V2 Small (transformers). IoU tracker + box growth for "approaching".
Slow loop: EasyOCR (multi-language) + a vision model through Ollama (default `gemma3:4b`, configurable).
Voice: faster-whisper (small) with language detect. TTS: browser speechSynthesis on the phone by default, Piper optional.
Client: plain HTML + JS. getUserMedia, Web Audio (panned tones), Vibration API, DeviceOrientation (heading), DeviceMotion (steps), Wake Lock.

## Layout
```
server/  config.py main.py fast_loop.py slow_loop.py navigator.py voice.py alerts.py landmarks.py evallog.py
client/  index.html app.js
scripts/ make_cert.py download_models.py
tests/   test_logic.py eval_log.csv
```

## Commands
- `python scripts/make_cert.py` (once)
- `python scripts/download_models.py` (once, with internet) then `ollama pull gemma3:4b`
- `python -m server.main` -> serves https://<hotspot-ip>:8443
- `DEMO_MODE=1 python -m server.main` runs with no ML models (UI and plumbing only)
- `python -m pytest tests -q`

## Build order (each step must pass its check before the next)
1. Scaffold + stream: phone page streams JPEG frames (~8 fps) and sends tap-to-talk WAV over HTTPS WebSocket. Check: frames arrive with the phone in airplane mode.
2. Fast loop + alert player: corridor check, head-level band, approaching objects, panned tone + short phrase, 3 s cooldown. Check: chair and hanging bag alert in under 1 s.
3. Voice: faster-whisper transcribes, intent parser, answers spoken on the phone, alerts interrupt. Check: "what's in front of me?" works.
4. Slow loop: OCR + VLM -> observation JSON (signs, doors, stairs), sign translation to the user's language. Check: printed "Room 204" and a French sign are read and translated.
5. Navigator: goal chain (floor, room), rules first, LLM fallback, 5 s silence guard. Check: blindfolded walk to a room in one corridor.
6. Landmark log + return trip. Check: walk back to the start.
7. Run the eval table in SPEC.md, film the demo in airplane mode, write the Devpost page.
Cut order if late: outdoor leg, click button, return trip. Never cut the fast loop or the offline proof.
