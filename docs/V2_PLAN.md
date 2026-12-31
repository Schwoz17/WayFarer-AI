# WayFarer AI v2: phone-only, offline, open from a link

Goal: anyone opens a link on their phone and WayFarer runs entirely on the phone. It needs no laptop and no install, and it works in airplane mode after the first load. v1 (the laptop server in `server/`) stays as "hub mode" for heavy models.

## Architecture

| Part | v1 (laptop) | v2 (phone, `web/`) |
|---|---|---|
| Object detection | YOLO11n on the laptop CPU | MediaPipe EfficientDet-Lite0, on the phone GPU (Apache-2.0) |
| Head-level / walls | Depth Anything V2 Small | Same model through Transformers.js, in a Web Worker (WebGPU, falls back to WASM) |
| Naming anything | Gemma 3 4B on request (slow) | MobileCLIP-S0 image encoder on 3–5 crops, about every 0.6 s, with a 27-name vocabulary (dustbin, pole, wall, door, gutter, kerb, pothole, stairs, generator, stall…). Text vectors are built once at deploy time (`scripts/build_vocab.mjs`) |
| Stairs and drop-offs | Vision model only | Depth geometry (`web/js/stairs.js`): fit the floor line, then find a sudden drop (stairs down, gutter, kerb) or rising ground that recedes (stairs up; a wall does not recede). Naming confirms it. If they disagree, it says "not sure, stop and check with your cane" |
| Stair guidance | None | Seen → align ("turn slightly left") → edge ("Stop. First step just ahead, find it with your cane, hold the handrail") → climbing (prompt every 5 s) → end ("stairs seem to end, check with your cane") |
| Hazard logic | `server/fast_loop.py`, `alerts.py` | `web/js/hazards.js`, `alerts.js` (line-by-line port, same tests) |
| Alerts | Phone plays what the laptop sends | Phone decides and plays: panned tones, vibration, speech |
| "Guide lost" | WebSocket heartbeat | Watchdog on the detector loop and the camera track |
| Offline | Laptop hotspot | Service worker caches the app and models |
| Live demo | None | GitHub Pages (`.github/workflows/pages.yml`) |

Safety rules carried over from CLAUDE.md:
- The detector loop never waits for depth (depth runs in a worker).
- Alerts interrupt speech.
- A soft tick plays when nothing has been said for 5 s.
- The app never says "safe to cross".
- It never guesses a direction.
- No frames are stored.

## Stages (each one has a check)

1. **Safety loop on the phone (done in code).** Camera, detector, depth worker, hazards, alert player, watchdog, eval log export, offline cache, Pages deploy.
   - *Check:* node unit tests (37), a headless Chrome demo run with all 4 scripted hazards, and graceful failure when models are missing.
   - *Still to check on a real phone:* fps, alert latency, and depth speed.
1b. **Naming and stairs (done in code).** Naming obstacles with MobileCLIP, stairs up and down, drop-offs, and stair guidance in 6 languages.
   - *Check:* 57 unit tests, including synthetic stair, drop and wall depth maps and every guidance step. A Chrome run with stand-in models fed a staircase moving closer, and it gave the full guidance sequence. "What's ahead?" named a dustbin and a pole.
   - *Still to check on a real phone:* naming accuracy and stair detection on real staircases (UNILAG buildings, hostel stairs), indoors and outdoors.
   - *Licence note:* MobileCLIP weights use Apple's licence (fine for research and competitions). Swap in `Xenova/clip-vit-base-patch32` (MIT) for a commercial release.
   - *Upgrade path:* fine-tune the detector on a Lagos hazard dataset (gutters, kerbs, okadas, stalls, stairs) for named boxes at full speed.
1c. **Room numbers, navigation, phone position, torch, find guide, Nigerian voices (done in code).**
   - **Reading:** PP-OCRv4 mobile through ONNX Runtime Web in a worker (`ocr-worker.js`, `ocr.js`). It reads about once a second while navigating, less often while the phone is moving, and confirms a number across 2 of 3 reads.
   - **Navigator:** a line-by-line move of v1 (`navigator.js`): door-number trend, odd/even side, wrong way, wrong floor, room-range signs, 5 s silence guard, "not sure, stop and turn".
   - **Commands:** Talk button (Web Speech, on-device where Chrome supports it), typed commands and quick buttons (`intent.js`). Spoken numbers work ("room two oh four").
   - **Phone position and light:** orientation-sensor check (camera pointing at the floor, the ceiling, or tilted) with a concrete fix, a covered-camera alert, and the torch switched on automatically in the dark while reading or finding (`posture.js`).
   - **Find the door, exit or a chair:** beeps get faster and higher as you face the target, panned left or right. It uses detector boxes, naming on 5 vertical strips, and OCR exit signs (`find.js`).
   - **Nigerian voices:** Piper voices distilled from YarnGPT2 speech (`voice/`, `web/js/piper.js`, `voice-worker.js`). It speaks English until a voice is installed. Yoruba, Hausa and Igbo text is an AI draft that needs native-speaker review (`voice/REVIEW_*.md`).
   - *Check:* 88 unit tests. A Chrome run with stand-in models: "take me to room two oh four" walked 201→202→203→204 with correct side guidance and arrival, "find the door" found a door on the right and beeped, and the floor-pointing warning fired.
   - *Still to check on a real phone:* OCR speed and accuracy on real door plates in corridor light (target: under 2 s per read), and whether Chrome's speech recognition works offline on your phone.
1d. **UI upgrade (done in code).**
   - Live hazard radar inside the "What's ahead?" button: walking path, things by angle and distance, warnings in red with a pulse, stairs icon, find-arrow. It's for low-vision users, helpers and demos, and is aria-hidden.
   - Colour-coded mode banner (Watching, Going to room 204, Finding door, Stairs, Guide lost), a strip showing the room numbers seen so far, and a red flash on warnings.
   - First-run setup: language, phone-position check with live ✓/↓/↑, left/right sound and vibration test, spoken tutorial.
   - Helper view as a dashboard (commands, camera with path overlay, live numbers, models, recent events).
   - Logo and type system.
   - Settings: text size, 3 high-contrast themes, talking speed, quiet mode, beeps on/off, vibration-only. Reduced motion is respected.
   - The two big buttons and all screen-reader labels are unchanged.
2. **Reading signs and room numbers.** Uses PP-OCRv4 mobile (det + rec, ONNX, Apache-2.0) through onnxruntime-web, run only on regions likely to hold text. Includes the room-number parser, floor parser and phrasebook translation from `server/slow_loop.py`.
   - *Target:* "Room 204" read in under 2 s on a mid-range phone, in corridor light.
3. **Voice and navigator.** Uses Web Speech recognition (on-device where Chrome supports it), with buttons as the fallback. Ports `server/navigator.py`: goal chain, door-number trend, wrong-way detection, the 5 s silence guard and "not sure, stop and turn".
4. **Landmarks and return trip.** Ported from `server/landmarks.py`, stored in memory only.
5. **Evidence pack.**
   - Pre-registered trial protocol, with a baseline (cane only, and the v1 laptop).
   - Trials with blind and low-vision users (consent, sighted spotter, indoors first).
   - Latency and accuracy tables from exported logs.
   - Demo video filmed in airplane mode.
6. **Optional native wrapper** (Capacitor, Android) for running with the screen off and faster inference.

## Trial metrics (filled from `Export log (CSV)`)
- Median and 90th-percentile alert latency (camera capture to alert), per phone model.
- Hazard recall: did it alert for each staged obstacle (chair, hanging bag, door edge, person approaching)?
- False alerts per minute of walking.
- Room-finding success rate and time (stage 2 onward), against a cane-only baseline.
- "Guide lost" events and recovery.
