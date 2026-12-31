# Wayfarer AI

**Walk any building, and the streets between them, in any language, with no internet.**

Wayfarer AI is an offline, multilingual sighted guide for blind and low-vision
people. A chest-mounted Android phone streams its camera, microphone and sensors
to a laptop over the laptop's own Wi-Fi hotspot. Every model runs on the laptop.
Wayfarer reads signs, room numbers and arrows, translates them into the user's
language, warns about hazards in the walking path (target: under a second), leads
the user along offline OpenStreetMap paths to a building, finds its entrance and
then the named room, and takes them back the way they came. It adds to the
white cane; it never replaces it.

**Status (11 Dec 2026):** tested offline on real hardware in a hostel corridor.
Navigation start, guidance, head-height alerts and the "not sure" / "guide lost"
safety fallbacks work. On a CPU-only laptop, alerts took 1.4–3.6 s and
room-number OCR was too slow in low light, so the sign wasn't read. Sign
translation, the return trip and outdoor routing are covered by the automated
tests and demo mode, not yet by real-world trials. See the demo video and
[Known gaps](#known-gaps).

Design: [`SPEC.md`](SPEC.md) · Rules for this repo: [`CLAUDE.md`](CLAUDE.md)

```
phone (Chrome, chest mount)  --HTTPS WebSocket over the laptop hotspot-->  laptop (python -m server.main)
  camera 8 fps, tap-to-talk,                                                 fast loop: YOLO + depth -> alerts (<1 s)
  compass, steps, GPS                                                        slow loop: EasyOCR + gemma3:4b (Ollama)
  speech, panned tones, vibration  <-----------------------------------     navigator, landmark log, voice
```

---


## Phone-only app (v2, in progress)

WayFarer is moving onto the phone: open a link, tap **Start**, and everything runs on the phone, offline after the first load. Code is in [`web/`](web/) and the plan is in [`docs/V2_PLAN.md`](docs/V2_PLAN.md).

- **What it does on the phone:**
  - Hazard warnings, naming obstacles (dustbin, pole, gutter…), and stair guidance.
  - Reading room numbers and "take me to room 204".
  - "Find the door, exit or a chair" with a beeping guide.
  - Phone-position check and automatic torch.
  - 6 languages, plus Yoruba, Hausa and Igbo (beta) with WayFarer's own voices ([`voice/`](voice/README.md)).
- **Deploy:** connect the repo on [Netlify](https://www.netlify.com/). `netlify.toml` sets the build (tests, then model download) and the headers that let the models use several CPU cores. A GitHub Pages workflow is also included, manual-only.
- Try the scripted demo (no camera needed): `…/index.html?demo=1`
- Run locally: `node scripts/fetch_web_assets.mjs`, then `python -m http.server -d web 8000`, then open http://localhost:8000
- Tests: `node --test web/tests/*.test.mjs`
- Tune in the field with address-bar settings, e.g. `?HEAD_MIN_COVER=0.25&ALERT_COOLDOWN_S=6`

## Run on my laptop

These are exact commands for **Windows 10/11** in **PowerShell**. Do steps 1–7
once, at home, **with internet**. From step 8 on, nothing needs internet.

### Before you start

- Install **Python 3.11** (64-bit) from <https://www.python.org/downloads/windows/>.
  In the installer, tick **Add python.exe to PATH**.
- Install **Git** from <https://git-scm.com/download/win>.
- Install **Ollama for Windows** from <https://ollama.com/download>. It runs in
  the background after installing (llama icon in the system tray).
- On the **phone**: install the offline speech voices you need. Open Android
  **Settings → Text-to-speech output → Speech Services by Google → ⚙ → Install
  voice data**, and download each language you'll use (e.g. English, French).
  Without them, the phone can't speak in airplane mode.

### 1. Get the code

```bash
git clone https://github.com/Schwoz17/WayFarer-AI.git
```

```bash
cd WayFarer-AI
```

### 2. Create a virtual environment and activate it

```bash
py -3.11 -m venv .venv
```

```bash
.venv\Scripts\Activate.ps1
```

If PowerShell says running scripts is disabled, run this once, then activate again:

```bash
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

(In the old Command Prompt, activate with `.venv\Scripts\activate.bat` instead.)

### 3. Install the Python packages

```bash
python -m pip install --upgrade pip
```

```bash
pip install -r requirements-ml.txt
```

This installs the CPU build of PyTorch, which works on any laptop. **Only if you
have an NVIDIA GPU**, swap in the CUDA build afterwards (faster fast loop):

```bash
pip install --force-reinstall torch torchvision --index-url https://download.pytorch.org/whl/cu124
```

(Just want to try the UI first? `pip install -r requirements.txt` is enough for
demo mode; see [Demo mode](#demo-mode-no-models).)

### 4. Turn on the laptop's hotspot

**Settings → Network & internet → Mobile hotspot → On.** Note its network name
and password (Edit). Windows always gives the laptop the address
`192.168.137.1` on its own hotspot.

If Windows won't turn the hotspot on without an internet connection, turn it
on while the laptop is still connected to Wi-Fi; see [Known gaps](#known-gaps)
for other options.

### 5. Make the HTTPS certificate

Phones only allow the camera on HTTPS. With the hotspot on, run:

```bash
python scripts\make_cert.py
```

It prints the addresses the certificate covers. `192.168.137.1` is always
included. Re-run it if the laptop's address ever changes.

### 6. Download the models (about 1.5 GB, once)

```bash
python scripts\download_models.py
```

This fetches YOLO11n, Depth Anything V2 Small, CLIP, the EasyOCR language packs
(English/French and Arabic/English by default), and faster-whisper `small` into
`models\`. Each step reports **OK** or **FAILED**. Re-run it until every line
says OK. To fetch a single step again, use `--only depth` (or `yolo`, `clip`,
`ocr`, `whisper`).

### 7. Download the vision-language model

```bash
ollama pull gemma3:4b
```

Check that it works: `ollama run gemma3:4b "say hi"` (type `/bye` to leave).

### 7b. Download the map of your outdoor area (once, with internet)

Only needed for the outdoor leg. See [Outdoor leg](#outdoor-leg-offline-maps) for details.

```bash
python scripts\download_area.py "University of Lagos, Akoka" --radius 800
```

### 8. Start the server

```bash
python -m server.main
```

Wait for the `[models] ... ready` lines (30–90 s the first time). The fast loop
starts working before the rest have loaded. Leave this window open. Stop with `Ctrl+C`.

### 9. Allow port 8443 through Windows Firewall

The first time the server starts, Windows may show a firewall prompt. Tick
**both Private and Public** and click **Allow**. To add the rule by hand
instead, open **PowerShell as Administrator** (Start → type PowerShell →
right-click → Run as administrator) and run:

```bash
New-NetFirewallRule -DisplayName "Wayfarer AI 8443" -Direction Inbound -Protocol TCP -LocalPort 8443 -Action Allow -Profile Any
```

### 10. Find the laptop's IP address on its hotspot

```bash
ipconfig
```

Look for the adapter named like **Wireless LAN adapter Local Area Connection\* 10**
(the hotspot adapter). Its **IPv4 Address** is the one to use, almost always
`192.168.137.1`. If you connect the laptop to some other network instead (a
phone hotspot or a travel router), use the IPv4 address of that Wi-Fi adapter,
and re-run `python scripts\make_cert.py` so the certificate covers it.

### 11. Open it on the phone

1. Phone: **Settings → Wi-Fi** → join the laptop's hotspot.
2. Open **Chrome** and go to `https://192.168.137.1:8443`. Type the `https://`.
3. Chrome says **Your connection is not private**. This is expected with a
   self-signed certificate. Tap **Advanced → Proceed to 192.168.137.1 (unsafe)**.
4. Tap **Start Wayfarer**. Allow **camera**, **microphone**, **location** and,
   if asked, **motion sensors**.
5. The top bar should show a green dot, `connected` and about `8 fps`. If the
   model list says `not loaded: …`, that part isn't running (see the server window).
6. Now switch the phone to **airplane mode**, then turn **Wi-Fi back on** and
   check it rejoins the hotspot. Turn the laptop's other Wi-Fi off too.
   Everything keeps working.

Tap anywhere on the big button and speak. It stops listening on its own after a
short pause, or tap again. Examples:

| Say | What happens |
|---|---|
| "Take me to Room 204" / "Emmène-moi à la salle 204" | Navigates: signs, stairs, room numbers, arrival |
| "I'm on floor 1" | Tells the navigator the current floor (otherwise it infers it from door numbers) |
| "What's in front of me?" | Scene description (vision model; falls back to detected objects) |
| "Is anyone at the desk?" | Free question, answered from the camera |
| "Read the signs" | Reads and translates every sign in view |
| "Where are the toilets?" / "Find the exit" | Navigates to a place by its signs |
| "Take me back" | Return trip over the landmarks logged on the way in |
| "Skip" | During the return trip: move on to the next landmark |
| "Where am I?" · "Repeat" · "Stop" · "Carry on" · "Help" | |
| "Speak French" | Switch language (also switches by itself when you speak another language) |
| "Save this route" | Keeps the landmark log in `routes\` (otherwise it is deleted at the end of the trip) |
| "Take me to the Main Library" / "Emmène-moi à la bibliothèque" | Outdoors: walking route on the offline map, turn by turn |
| "Take me to room 204 in the Faculty of Engineering" | Outdoors to the building, then its entrance, then the room |
| "One" / "the second one" | Picks from the top 3 when a place name matches several places |
| "List maps" | Names the offline maps on the laptop |

A sighted helper can open **Sighted helper / testing tools** at the bottom of
the page to type commands, use quick buttons, pick the language, or mute tones.
A Bluetooth clicker that sends Enter, Space, Page Up/Down or media keys also
works: **one press** = "what's in front of me?", **double press** = repeat.

### Settings

Set these before `python -m server.main`, for example
`$env:OLLAMA_MODEL="gemma3:12b"` in PowerShell (or `set OLLAMA_MODEL=gemma3:12b`
in Command Prompt). All of them are in [`server/config.py`](server/config.py).

| Variable | Default | Meaning |
|---|---|---|
| `DEMO_MODE` | `0` | `1` = no models at all (fake detections, OCR and speech) |
| `USER_LANG` | `en` | Starting language (the phone's choice overrides it) |
| `OLLAMA_MODEL` | `gemma3:4b` | Any Ollama model; a model without vision gets OCR-only observations |
| `USE_VLM` | `1` | `0` = never call Ollama |
| `OCR_LANGS` | `en,fr;ar,en` | EasyOCR readers, `;`-separated. Add Japanese with `en,fr;ar,en;ja,en` (and re-run `download_models.py --only ocr`) |
| `START_FLOOR` | empty | Floor the walk starts on, if you know it |
| `PIPER_VOICE` | empty | Path to a Piper `.onnx` voice for server-side speech (`download_models.py --piper en_US-lessac-medium`, then `pip install piper-tts`) |
| `SLOW_PERIOD_S` | `2.5` | Seconds between slow-loop observations |
| `DEPTH_NEAR_RATIO` | `0.90` | Lower = warns earlier about obstacles (more false alerts) |
| `ALERT_COOLDOWN_S` | `3` | Seconds between alerts about the same object |
| `PORT` | `8443` | HTTPS port |
| `MAPS_DIR` | `maps` | Where offline map areas are stored |
| `MAP_SAMPLE` | `0` | `1` = also use the bundled fictional sample map (always on in demo mode) |
| `OFF_ROUTE_M` | `25` | Further than this from the route (2 fixes in a row) = re-route |
| `OUT_ARRIVE_M` | `15` | Outdoor arrival distance |
| `DEMO_GPS` | same as `DEMO_MODE` | Fake GPS walk on the sample map |
| `DEMO_WALK_SPEED` | `4` | Fake walker speed in m/s (a real walk is about 1.2; the demo is sped up) |

---

## Demo mode (no models)

Runs the whole system, the phone page included, with fake detections, a
scripted corridor of signs and door numbers, and canned speech recognition.
Use it to check the phone, the network and the firewall before the real thing.

```bash
$env:DEMO_MODE="1"; python -m server.main
```

Say (or tap **Room 204**) "Take me to Room 204". The fake walk passes a French
sign, stairs, rooms 201–204 and arrives. Then say "Take me back". The fake
hazards repeat every 30 s: a person approaching from the left, a chair ahead, a
bag at head height, and a car approaching on the right. Close the window and
run `Remove-Item Env:DEMO_MODE` (or open a new PowerShell) to go back to real models.

**Outdoor demo.** Demo mode also fakes a GPS walk on a small bundled map of a
**fictional** campus (`maps/sample/`, no download needed). Tap **Outdoor demo**
(or say "Take me to room 204 in the Main Library"). The walker starts at the
Campus Gate Bus Stop and walks at 4 m/s, about three times walking speed. It
misses the first turn on purpose, so you hear the re-route. At the library you
hear "You're at the building. Looking for the entrance." The scripted camera
finds the "Entrée" sign, and the indoor walk to Room 204 follows. Try also
"Where am I?", "Take me to engineering" (two matches, so it asks you to choose),
and "List maps". Try it without models in the terminal: `python -m server.outdoor`.

---

## Outdoor leg (offline maps)

Outdoors, Wayfarer routes on **OpenStreetMap data stored on the laptop**. Download
an area once, at home with internet. On the day, nothing touches the internet.
It works for any place in the world that OpenStreetMap covers.

```bash
python scripts\download_area.py "University of Lagos, Akoka"
python scripts\download_area.py "Gare de Lyon, Paris" --radius 800
python scripts\download_area.py 6.510,3.385,6.525,3.400 --name unilag-akoka
python scripts\download_area.py --list
```

- A **place name** is looked up with Nominatim. Its outline is used, or with
  `--radius 800` a square of 800 m around it. A **bbox** is `south,west,north,east`
  in degrees (read it off openstreetmap.org → Export). Areas over 30 km² need
  `--force`. A campus is usually 1–5 km².
- It saves `maps\<area>\graph.json` (walkable paths, with steps and crossings
  marked), `places.json` (named buildings, entrances, gates, bus stops, shops,
  amenities, with **every name variant**: `name`, `name:en`, `name:fr`,
  `name:ar`, `alt_name`, `ref`…) and `meta.json`. Keep as many areas as you like;
  the server uses the one the GPS fix falls in.
- It uses only the Python standard library (no osmnx needed; if osmnx is
  installed, it is used for the name lookup). Map data: © OpenStreetMap
  contributors, ODbL.

**Which area to download for the demo:** the place you will film. The outdoor
part needs a route of about 200–500 m from an outdoor start (a gate or a bus stop)
to the building with the room. Download that building's name with
`--radius 600`, for example `"Faculty of Engineering, University of Lagos" --radius 600`.
Then check that the building and its entrance made it into the download:

```bash
python -m server.outdoor maps\university-of-lagos-akoka "Faculty of Engineering"
```

This prints how well the name matched, whether a mapped entrance was found, and
the walking route from the middle of the map. If the building has no name in
OpenStreetMap, add it there (it's a public wiki) before downloading. Download
again the day before; edits show up within minutes.

**How it guides.** The route is the shortest walking path (A*) on the local
graph. Instructions come in clock-face terms from the compass ("Turn to your 2
o'clock and walk along Senate Lane"), then "In 30 metres, turn left onto
Library Walk" and "Turn left now". There are warnings before crossings ("Stop at
the kerb and listen for traffic. I can't judge traffic for you"; it never says a
road is safe) and before steps. If you are more than 25 m off the route for two
GPS fixes, it finds a new route from where you are. A destination counts as
reached within 15 m. The position is a weighted average of the last 5 GPS fixes.
"Where am I?" gives the nearest street and named place. It is never silent for
more than 5 s. Hazard alerts from the camera keep priority and cut off route
instructions.

**Handover.** When the destination is a building, the route ends at its mapped
main entrance if there is one. On arrival you hear "You're at the building.
Looking for the entrance." The camera navigator then looks for entrance signs.
If you asked for a room ("take me to Room 204 in the Main Library"), room-finding
indoors starts at the entrance.

## Tests

```bash
python -m pytest tests -q
```

246 tests. They need no models and no network. They cover all the pure logic:
the walking corridor, head-level band, depth check, tracker and approaching
objects, alert cooldown, fatigue control and escalation, the "never say safe to
cross" filter, intent parsing (spoken numbers, English and French), room-number,
range, floor and arrow parsing, the phrasebook, the navigator rules and silence
guard, the landmark log, route reversal and the return trip, and the outdoor leg
(map conversion, A* routes, turn wording, crossings and steps, off-route
re-routing, arrival, GPS smoothing, multilingual fuzzy place search, the top-3
choice). On top of that come WebSocket end-to-end runs in demo mode (there and
back, and the outdoor walk from bus stop to building to entrance to room) and the slow loop against
a fake Ollama server (vision model, text-only model, Ollama down).

Each module also runs on its own with a demo: `python -m server.fast_loop`,
`server.alerts`, `server.voice`, `server.slow_loop`, `server.navigator`,
`server.landmarks`, `server.evallog`, `server.outdoor`.

## Evaluation

Every alert, instruction, answer, landmark and latency is logged with a
timestamp to `tests/eval_log.csv`. For each test trial in the SPEC table
(room finding, hazard recall, sign reading, return trip…), add a row by hand to
`tests/eval_trials.csv`. Then run:

```bash
python scripts\eval_report.py --since 2026-12-10T09:00
```

It prints the median alert latency (frame → sound, measured on the phone's own
clock), alerts per minute, answer latency, slow-loop time, the longest silence
while navigating, trips completed, and the pass rate per test.

## How it works

| File | Role |
|---|---|
| `client/index.html`, `client/app.js` | Phone: camera frames (8 fps JPEG), tap-to-talk 16 kHz WAV, compass/steps/GPS, speech with priority (alert > guide > answer), panned tones, vibration, wake lock, "Guide lost" watchdog, click button |
| `server/main.py` | FastAPI + one WebSocket per phone; separate worker threads for the fast loop, slow loop, voice and embeddings |
| `server/fast_loop.py` | YOLO11n + Depth Anything V2 Small; centre-third walking corridor, head-level band, floor-referenced depth check, IoU tracker with box growth for approaching objects |
| `server/alerts.py` | Alert phrases (6 languages), 3 s per-object cooldown, escalation bypass, mute minor objects when standing still, "safe to cross" filter |
| `server/slow_loop.py` | EasyOCR + Ollama → observation JSON (signs, doors, stairs, lift); offline phrasebook; OCR-only fallback |
| `server/navigator.py` | Goal chain and rules; constrained LLM fallback; 5 s silence guard |
| `server/landmarks.py` | Landmark log, turn detection, route reversal, return-trip matching (OCR / stairs / compass / CLIP embedding) |
| `server/voice.py` | faster-whisper + Silero VAD, intent parser, optional Piper |
| `server/i18n.py` | English and French phrases for the guide |
| `server/evallog.py` | `tests/eval_log.csv` |
| `server/outdoor.py` | Offline outdoor leg: A* walking routes, turn-by-turn, crossings/steps, off-route re-routing, GPS smoothing, multilingual fuzzy place search, demo GPS walker |
| `scripts/` | `make_cert.py`, `download_models.py`, `download_area.py` (OpenStreetMap areas), `make_sample_map.py`, `eval_report.py` |

Safety path: the fast loop runs on its own thread on the newest frame only and
sends alerts directly; it never waits for OCR, the slow loop or the language
model. The phone stops any other speech when an alert arrives.

Privacy: no account. Frames are processed in memory and never written to disk.
The landmark log keeps only labels, headings, step counts and embeddings, in
memory, and is dropped at the end of the trip unless the user says "save this route".

---

## Demo checklist

Filming the blindfolded trip in airplane mode, in one take.

**The day before**
- [ ] `python -m pytest tests -q` passes; `download_models.py` says OK for every step; `ollama run gemma3:4b "hi"` answers.
- [ ] Offline voices for each demo language are installed on the phone.
- [ ] Pick the building and the room. Walk it once sighted with the app on, and check `python scripts\eval_report.py`: alert latency under 1 s, no silences over 5 s.
- [ ] Print a French sign (e.g. "Salles 200-220 ↑" and "Sortie →") and an Arabic or Japanese sign, A4, big letters, and tape them on the route (with permission).
- [ ] If needed, set `$env:START_FLOOR="1"` for the starting floor.
- [ ] Outdoor leg: `python scripts\download_area.py "<your building>" --radius 600` (with internet). Then, with the server running, walk the outdoor route once sighted and check that "Where am I?" names the right street and that the turns come at the right corners.
- [ ] Charge the phone, the laptop and the headphones. Bring the laptop charger.

**On the day**
- [ ] Laptop: hotspot **on**, every other network **off** (Wi-Fi disconnected, Ethernet unplugged). Start the server; wait for the `ready` lines.
- [ ] Phone: join the hotspot, open the page, **Start Wayfarer**, then airplane mode with Wi-Fi back on.
- [ ] **Film the proof first**: phone screen showing airplane mode, the laptop's network icon showing no internet, and the green `connected` dot.
- [ ] Chest strap: phone in landscape or portrait, rear camera level and pointing forward, slightly down, so the floor about 1 m ahead is at the bottom of the picture. Screen facing the body.
- [ ] Bone-conduction or single-ear headphones on, so street sound stays audible. Volume up.
- [ ] Cane in hand. Sighted spotter walks one step behind and to the side, out of frame, and stays close the whole time.
- [ ] Laptop in a backpack carried by the spotter, or on a table within hotspot range (about 10–20 m indoors; test it).

**The take**
1. Blindfold on, outside (stand in the open for 30 s first so the GPS settles). "Take me to Room 204 in <building>." Film a turn, the arrival, "Looking for the entrance", the entrance.
2. Inside: the sign reading in French, the stairs, the room numbers and the arrival. (Short on time: start indoors with "Take me to Room 204".)
3. Staged hazard: the spotter or a helper walks towards the user from the left → "Person approaching, left" cuts off the guide.
4. A hanging bag or a coat on a hook at head height in the path → head-level alert.
5. "What's in front of me?" and "Is anyone at the desk?"
6. At the room: "Take me back." Film the landmarks being confirmed, back to the start.
7. Pull the plug on the laptop's Wi-Fi (or stop the server) to show "Guide lost, please stop" within 2 s.

**Also record (for the write-up)**: failure cases (a glass door, a dark corridor,
a crowded hallway, an icon-only sign, a mirror, turning the wrong way on purpose)
and, with consent, a blind or low-vision tester's comments.

---

## Known gaps

Built in a cloud sandbox without the phone, a camera, a GPU or Ollama, so:

1. **Not yet run on a real phone or real camera images.** The phone page was
   tested end to end in headless Chromium with a fake camera and microphone:
   8 fps streaming, alerts, navigation, tap-to-talk WAV upload and the
   "Guide lost" watchdog. Android Chrome specifics (wake lock, compass,
   step counter, offline voices) still need checking on the device.
2. **Model weights partly untested.** YOLO11n and EasyOCR were downloaded and
   run for real here: YOLO takes 36 ms per frame on CPU, and EasyOCR read "Salles 200-220",
   "Sortie" and "204" from a rendered sign. Hugging Face is blocked in this sandbox, so
   **Depth Anything V2**, **CLIP** and **faster-whisper** were never downloaded.
   The depth and CLIP code paths were checked with tiny random models; real
   speech transcription has not run. `download_models.py` fetches all three on your laptop.
3. **Ollama / gemma3:4b not run.** The client was tested against a fake Ollama
   server (vision, text-only and down). Prompt quality, JSON reliability and the
   2–4 s target need checking on the laptop. With a slow CPU, try
   `$env:SLOW_PERIOD_S="4"`.
4. **Thresholds are untuned.** `DEPTH_NEAR_RATIO`, `HEAD_BAND_FRAC`,
   `BOX_NEAR_HEIGHT` and `APPROACH_GROWTH` are first guesses. Tune them on
   the first sighted walk with `tests/eval_log.csv`. The depth check assumes
   the camera sees the floor about 1 m ahead at the bottom of the picture.
5. **Drop-offs and stairs going down are not a fast-loop hazard.** YOLO's COCO
   classes have no stairs or doors. Stairs come from the slow loop (OCR + the
   vision model), 2–4 s later, and the depth check looks for things sticking up,
   not holes. The cane remains essential for kerbs and downward stairs.
6. **Distances are rough.** Distance to a door plate is estimated from its text
   height. Arrival is announced within about 2 m, and the user confirms the
   door with the cane or hand.
7. **Room-numbering assumption.** Floor = room number ÷ 100 (204 → floor 2).
   Buildings that number differently need "I'm on floor N" or `START_FLOOR`.
8. **The return trip relies on the step counter and compass.** Signs and
   door plates often face one way, so on the way back they may be invisible.
   Those landmarks are passed by step count ("We should have passed…") or with
   "skip". Stairs, turns and CLIP image matching confirm the rest. The phone's
   step counter and the compass (indoors, near steel) are approximate.
9. **Voice.** Tap to talk, not always listening. The phone stops recording
   after ~1.2 s of quiet, using a simple energy detector; Silero VAD runs inside
   faster-whisper to trim silence. Barge-in means tapping cancels speech; there is no hands-free barge-in.
10. **Languages.** Guide phrases are English and French. Alert phrases are
    English, French, Spanish, Portuguese, German and Arabic. Sign meanings and
    answers come from the vision model in any language it handles, otherwise
    from the offline phrasebook. Non-Latin sign text is described ("Sign in
    Arabic: exit") rather than read aloud.
11. **Hotspot without internet.** Some Windows builds refuse to start Mobile
    Hotspot with no internet connection. Turn it on while connected; it
    usually stays up after you disconnect. Alternatives: a cheap travel router
    with no uplink, or the phone's own hotspot with the laptop joined to it.
    In that case use the laptop's IP on that network and re-run `make_cert.py`.
12. **Not built (cut order in SPEC):** the online boost (P2). The outdoor leg
    and the Bluetooth click button (P1) are done. The click button works with
    buttons that send keyboard keys; volume-key buttons can't be read by a web page.
13. **Self-signed certificate.** Each phone has to accept the warning once,
    and again whenever the certificate is regenerated.
14. **Outdoor leg: map download not run here.** Overpass and Nominatim are
    blocked in this sandbox. So `download_area.py` was tested on hand-written
    Overpass-format data, and on the fictional sample map, which goes through the
    same converter, but never against the live servers. Run it at home and
    check the numbers it prints. If Overpass is busy, it retries and then
    tries a mirror; try again later or use a smaller `--radius`.
15. **Outdoor leg: GPS and compass are the weak points.** Phone GPS is often
    5–20 m off, worse next to tall buildings and under trees. So turns can be
    announced a few metres early or late, and arrival is "within 15 m". The
    camera then finds the door. The compass is disturbed by steel and cars.
    The heading is computed for the back camera of an upright, chest-mounted
    phone; check it on the device (Chrome Android). Turn instructions say
    left/right relative to the route, so they don't depend on the compass; the
    first direction and the "route is behind you" check do.
16. **Outdoor leg: map quality.** Routes follow OpenStreetMap only. Missing
    footpaths, unnamed buildings or a missing entrance node give longer routes,
    "this path" instead of a street name, or a stop near the building's
    centre. Crossings are warned about only where they are mapped, and the
    guide cannot see traffic lights or judge traffic. The sample campus is
    fictional, and its demo walker is sped up and drawn from the route itself.
    The language of street names is whatever OpenStreetMap has; outdoor phrases
    are English and French.
17. **Python version.** The target is 3.11, as in CLAUDE.md; development and
    tests ran on 3.13. A syntax check (vermin) confirms nothing newer than 3.11 is used.
