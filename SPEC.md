# Wayfarer AI — Technical Documentation

Dec 8, 2026 · @Muiz Adeyemi

## Overview

Wayfarer AI is an offline, multilingual sighted guide that runs on an
ordinary phone. It takes a blind or low-vision person door to door:
along the street, into an unfamiliar building, and to the exact room,
then back the way they came. It needs no internet, no special hardware,
and no one to map the route first.

**One line:** walk any building, in any language, with no internet.

**Who it is for:** blind and low-vision people anywhere in the world,
especially in unfamiliar places: a new office, a hospital, a campus, or
a city abroad where the signs are in another language. It is used
alongside the white cane, never instead of it.

**The problem:** GPS gets a blind person to roughly the right place,
then stops. It is often off by several metres outdoors and does not work
indoors at all. The last stretch — which door, which floor, which room —
still depends on asking a stranger. Existing tools either describe a
scene on request (Be My Eyes, Gemma Vision), steer around obstacles
(Shepherd), or need a sighted person to record a route first.

**What is new:**

- **Navigation by reading the building.** Wayfarer reads signs, room
  numbers, arrows and lift panels, and reasons its way to the target
  room the way a sighted person would. No indoor map is needed.

- **Signs translated into the user's language.** A sign in French,
  Arabic or Japanese is spoken in the user's own language.

- **Automatic return trip.** Landmarks are logged silently on the way
  in, so "take me back" works with no setup.

- **Fully offline.** Every model runs on local hardware; the demo works
  in airplane mode.

Built solo by Muiz Adeyemi for the AI OpenBuild hackathon on Devpost
(submission deadline 11 Dec 2026, 05:45 WAT).

## Goals, scope and non-goals

The hackathon build proves one continuous trip: street → building
entrance → stairs → the right room → back out, blindfolded, offline.

**Goals (must work at submission)**

1.  A blindfolded user reaches a named room in an unfamiliar building
    using only voice guidance.

2.  Hazards in the walking path (obstacles, head-level objects,
    approaching vehicles and people) are announced in under 1 second.

3.  Signs in at least three languages are read and spoken in the user's
    language.

4.  "Take me back" retraces the route using the landmarks logged on the
    way in.

5.  Everything above runs with the phone and laptop in airplane mode.

**Stretch goals (if time allows)**

- Outdoor leg with GPS routing on downloaded OpenStreetMap data.

- A cheap Bluetooth click button for "what's in front of me?".

- An optional online mode that swaps in a cloud model for richer answers
  when there is network.

**Non-goals for this build**

- A native app. The prototype is a web app on the phone with the models
  on a laptop over a local hotspot.

- Full SLAM or a metric indoor map.

- Saying a road is safe to cross. Wayfarer only reports what it sees.

- Replacing the cane or a guide dog.

## Features and user flows

Five core (P0) features, all voice-first. The user talks naturally and
can interrupt at any time; hazard alerts always interrupt the guide.

| Feature                      | What the user gets                                                                                          | Priority |
|------------------------------|-------------------------------------------------------------------------------------------------------------|----------|
| Indoor wayfinding by reading | "Take me to Room 204" → the guide reads signs, room numbers and lift panels and leads step by step          | P0       |
| Hazard alerts                | Spoken warning + left/right tone for obstacles, head-level objects, stairs, approaching people and vehicles | P0       |
| Sign translation             | Any sign read aloud in the user's language ("Toilettes — toilets, second door on your right")               | P0       |
| Return trip                  | "Take me back" retraces the logged landmarks in reverse                                                     | P0       |
| Ask anything                 | "What's in front of me?", "Is anyone at the desk?" answered from the live camera                            | P0       |
| Outdoor leg                  | Walking route on offline OpenStreetMap data; camera finds the real entrance or gate                         | P1       |
| Click button                 | One press for a scene description, double press to repeat                                                   | P1       |
| Online boost                 | Cloud model for richer answers when network exists                                                          | P2       |

### Flow 1: find a room in an unfamiliar building

1.  User: "Take me to Room 204."

2.  The navigator sets the goal as a chain: building entrance → floor 2
    → Room 204.

3.  The guide reads what the camera sees: "Sign ahead: Rooms 200 to 220,
    upstairs. Stairs are six steps ahead, slightly left."

4.  On the stairs: "Handrail on your right. Twelve steps up." The hazard
    loop watches for people coming down.

5.  On the corridor: "Room 201 on your right... 202... 204 is the next
    door on your right. Handle at waist height."

6.  On arrival: "You're at Room 204." The landmark log is saved for the
    return trip.

### Flow 2: hazard interrupt

1.  The fast loop detects a person approaching from the left at walking
    speed.

2.  The alert player cuts the guide mid-sentence, plays a left-panned
    tone and "Person approaching, left."

3.  The guide resumes: "Okay, carry on straight."

### Flow 3: take me back

1.  User: "Take me back the way we came."

2.  The navigator reverses the landmark log and turns left/right
    instructions around.

3.  The guide confirms each landmark as it is matched: "Stairs on your
    left now, going down."

### Flow 4: foreign sign

1.  The camera sees a sign in a language different from the user's.

2.  OCR extracts the text; the local model translates it and places it:
    "The sign says Sortie, exit, straight ahead."

## System architecture

The phone is a thin client; every model runs on a laptop over a local
hotspot, so nothing touches the internet. Two loops run side by side: a
fast safety loop and a slow understanding loop.

<img src="kit/media/image1.png" style="width:6in;height:3.25in"
alt="Wayfarer AI architecture · phone + offline laptop server" />

Wayfarer AI architecture · phone + offline laptop server

The fast loop feeds the alert player directly, so a hazard warning never
waits on OCR or the language model. The slow loop reads the scene and
hands observations to the navigator, which sends the next instruction
through the alert player's priority queue and logs landmarks for the
return trip. Speech goes back to the phone over the same WebSocket.

## Components

Six components on the laptop edge server, one thin client on the phone.
Latency figures are design targets to measure in testing, not results.

### 1. Phone client (web app)

- **Does:** captures camera frames (640×480, ~10 fps), microphone audio,
  GPS and compass; plays speech and stereo tones; vibrates on alerts.

- **Talks to the server over:** a WebSocket on the laptop's local
  hotspot. No internet.

- **Mounting:** chest strap, rear camera facing forward, so both hands
  stay free for the cane.

### 2. Fast loop (safety)

- **Runs:** every frame, ~10 fps.

- **Models:** YOLO (nano or small) for people, vehicles, bicycles,
  doors, stairs; Depth Anything V2 Small for relative depth from a
  single camera.

- **Logic:** a walking corridor (centre third of the frame, full height)
  is checked for objects closer than a depth threshold. The top band of
  that corridor catches head-level objects a cane misses. Tracked boxes
  that grow quickly are flagged as approaching.

- **Output:** an alert event {kind, side, urgency} straight to the alert
  player. Never waits on the slow loop.

- **Target:** under 1 s from frame to sound.

### 3. Slow loop (understanding)

- **Runs:** every 2–3 s, or immediately when the user speaks or the
  scene changes sharply.

- **Models:** OCR (PaddleOCR or EasyOCR, multi-language) for signs and
  room numbers; a small local vision-language model (Gemma 3n through
  Ollama) for scene questions, sign meaning and translation.

- **Output:** structured observations {signs\[\], doors\[\], stairs,
  landmarks\[\], answer?} to the navigator.

- **Target:** 2–4 s per observation on a laptop.

### 4. Navigator agent

- **Holds:** the goal chain (e.g. building → floor 2 → Room 204), the
  current sub-goal, and the landmark log.

- **Decides:** the next instruction from the latest observations. Rules
  first (room-number ordering, "upstairs" means find stairs or lift),
  the language model only when rules can't decide.

- **Keeps working when the model is slow:** the last instruction stands;
  it never goes silent for more than 5 s while walking.

### 5. Voice layer

- **Speech to text:** faster-whisper (small) with language auto-detect.

- **Text to speech:** Piper voices in the user's language.

- **Turn-taking:** Silero VAD for barge-in. The user can interrupt the
  guide; alerts can interrupt both.

### 6. Alert player

- **Plays:** a short tone panned left or right, then a two- to four-word
  phrase.

- **Priority:** alerts \> navigation instructions \> answers to
  questions.

- **Fatigue control:** one alert per object per 3 s; minor objects muted
  while stationary.

### 7. Landmark log and return trip

- **Records:** each confirmed landmark (sign, door, stairs, turn) with
  time, heading, step count since the last one and a frame embedding.

- **Return trip:** the log in reverse with left/right swapped; each
  landmark confirmed by matching the live frame embedding before the
  next instruction.

## Tech stack and hardware

Every component runs locally; nothing needs internet at demo time.
Download all model weights and map data in advance.

| Layer                 | Choice                                                      | Why                                           |
|-----------------------|-------------------------------------------------------------|-----------------------------------------------|
| Phone client          | Web app (HTML + JS), getUserMedia, Web Audio, Vibration API | Runs on any phone browser; no app store build |
| Transport             | WebSocket over the laptop's local hotspot                   | Works in airplane mode with Wi-Fi on          |
| Server                | Python 3.11, FastAPI, asyncio                               | One process, easy to stream                   |
| Object detection      | Ultralytics YOLO (nano/small)                               | Fast on CPU or a small GPU                    |
| Depth                 | Depth Anything V2 Small                                     | Depth from one camera, no LiDAR               |
| Tracking              | Simple IoU tracker + box-growth rate                        | Enough to flag approaching objects            |
| OCR                   | PaddleOCR or EasyOCR, multi-language packs                  | Reads Latin, Arabic and Asian scripts         |
| Vision-language model | Gemma 3n via Ollama                                         | Local scene questions and translation         |
| Speech to text        | faster-whisper (small)                                      | Offline, many languages, language detect      |
| Text to speech        | Piper                                                       | Offline, fast, many voices                    |
| Voice activity        | Silero VAD                                                  | Barge-in and turn-taking                      |
| Frame embeddings      | A small CLIP or DINOv2 model                                | Landmark matching for the return trip         |
| Outdoor routing (P1)  | OpenStreetMap extract + OSRM or a NetworkX walking graph    | Offline walking routes                        |

**Hardware for the demo**

- Any Android phone with a working rear camera and Chrome.

- A chest strap or lanyard mount for the phone.

- A laptop with at least 16 GB RAM; a GPU helps but is not required.

- Bone-conduction or single-ear headphones, so street sound stays
  audible.

- Optional: a cheap Bluetooth click button.

**Honest trade-off:** local models are slower and less detailed than
cloud models. The P2 online boost exists for when network is available,
but the demo is judged offline.

## Data formats and interfaces

All messages are JSON over one WebSocket. Binary frames (JPEG, PCM
audio) go on the same socket with a one-byte type prefix.

**Phone → server**

{"type": "sensors", "t": 1733650000.12, "gps": \[6.5158, 3.3898\],
"heading_deg": 84, "steps": 312}  
{"type": "user_said", "text": "Take me to Room 204", "lang": "en"}

**Server → phone**

{"type": "alert", "kind": "person", "side": "left", "urgency": 2, "say":
"Person, left"}  
{"type": "guide", "say": "Sign ahead: Rooms 200 to 220, upstairs.",
"lang": "en"}

**Slow-loop observation (internal)**

{  
"t": 1733650003.4,  
"signs": \[{"text": "Salles 200-220", "lang": "fr", "meaning": "Rooms
200 to 220", "arrow": "up", "side": "centre"}\],  
"doors": \[{"label": "204", "side": "right", "approx_m": 4}\],  
"stairs": {"seen": true, "side": "left", "approx_m": 3},  
"answer": null  
}

**Navigator state**

{  
"goal": \["building:Engineering", "floor:2", "room:204"\],  
"subgoal_index": 1,  
"last_instruction": "Stairs ahead, slightly left",  
"user_lang": "en"  
}

**Landmark log entry**

{"id": 7, "t": 1733650020.0, "kind": "stairs", "label": "stairs up",
"heading_deg": 90, "steps_since_prev": 14, "turn": "left", "embedding":
"\<512 floats\>"}

Coordinates and timestamps above are illustrative.

## Safety, privacy and known limits

Wayfarer is a guide and a warning layer, not a guarantee. The user stays
in control and keeps the cane.

**Safety rules**

- Hazard alerts come from the fast loop only and never wait for the
  language model.

- It never says a road is safe to cross. It reports only what it sees:
  "Car approaching from the left" or "No vehicles visible right now."

- When unsure, it says so and asks the user to stop and turn slowly,
  rather than guessing a direction.

- If the server connection drops, the phone says "Guide lost, please
  stop" within 2 s and vibrates.

- Onboarding tells the user, out loud, that it adds to the cane and does
  not replace it.

- Every test walk has a sighted spotter.

**Privacy**

- No account, no sign-up.

- Video and audio are processed on the local laptop and never uploaded.

- Frames are not stored. The landmark log keeps only labels, headings,
  step counts and embeddings, and is deleted at the end of a trip unless
  the user saves the route.

**Known limits**

- Glass doors, thin poles and wires are hard for single-camera depth.

- Low light and glare reduce OCR and detection accuracy.

- Icon-only or handwritten signs may not be read.

- The local vision-language model adds 2–4 s of delay to answers.

- Crowded corridors cause more false alerts.

- The prototype needs a laptop nearby; on-device models are the next
  step.

## Testing and evaluation

Every test runs offline, blindfolded, with a sighted spotter. Targets
are what the build aims for; record the real numbers in the Devpost
write-up.

| Test                  | How                                                                    | Metric                               | Target        |
|-----------------------|------------------------------------------------------------------------|--------------------------------------|---------------|
| Room finding          | 5 trips to a named room in different UNILAG buildings                  | Trips completed without spotter help | 4 of 5        |
| Spotter interventions | Same trips                                                             | Interventions per trip               | Under 1       |
| Hazard recall         | 20 staged obstacles incl. 5 head-level, 10 approaching people or bikes | Share announced before contact       | 80% or more   |
| False alerts          | 5 min walking a clear corridor                                         | Alerts per minute                    | Under 1       |
| Alert latency         | Timestamp frame vs sound, 30 events                                    | Median time                          | Under 1 s     |
| Sign reading          | 40 printed signs across English, French, Arabic and one Asian script   | Correct meaning spoken               | 85% or more   |
| Return trip           | 5 return walks after Flow 1                                            | Back at the start without help       | 4 of 5        |
| Answer latency        | 20 spoken questions                                                    | End of speech to first audio         | Under 4 s     |
| Offline proof         | Full demo trip in airplane mode                                        | Works end to end                     | Yes, on video |

**Failure cases to record and show:** glass doors, a dark corridor, a
crowded hallway, an icon-only sign, a mirror, and the user turned the
wrong way on purpose.

**Real users:** aim for at least one blind or low-vision tester for one
short session, quoted in the video with their consent.

## Build plan (one day, with Claude Code)

Everything is built today, in this order, each step working end to end
before the next starts. Claude Code writes the code; you run it, test it
on the phone and steer.

1.  **Scaffold and stream.** FastAPI server, WebSocket, phone web page
    that streams camera frames and mic audio over the laptop hotspot and
    plays back speech. Check: frames arrive at ~10 fps with the phone in
    airplane mode.

2.  **Fast loop.** YOLO + Depth Anything V2 Small, walking-corridor
    check, approaching-object flag, alert player with panned tones.
    Check: a chair and a hanging bag trigger alerts under 1 s.

3.  **Voice layer.** faster-whisper, Piper, Silero VAD, barge-in, alert
    priority. Check: "what's in front of me?" gets a spoken answer and
    an alert cuts it off.

4.  **Slow loop.** OCR + Gemma 3n through Ollama, producing the
    observation JSON. Check: a printed "Room 204" and a French sign are
    read and translated.

5.  **Navigator.** Goal chain, rules for room numbers, floors and
    stairs, model fallback, never silent over 5 s. Check: blindfolded
    walk to a room in one corridor.

6.  **Landmark log + return trip.** Embeddings, reverse route. Check:
    walk back to the start.

7.  **Test run and recording.** Run the evaluation table, film the demo
    in one take in airplane mode, write the Devpost page.

If time runs short, cut in this order: outdoor leg, click button, return
trip. Never cut the fast loop or the offline proof.

### Repo layout

wayfarer/  
CLAUDE.md \# project rules for Claude Code (below)  
server/  
main.py \# FastAPI app + WebSocket hub  
fast_loop.py \# YOLO + depth + corridor + tracker  
slow_loop.py \# OCR + Gemma 3n observations  
navigator.py \# goal chain, rules, landmark log  
voice.py \# faster-whisper, Piper, VAD  
alerts.py \# priority queue, tones, fatigue control  
config.py \# thresholds, model paths, languages  
client/  
index.html \# phone UI, large single button  
app.js \# capture, WebSocket, audio, vibration  
models/ \# downloaded weights (git-ignored)  
tests/  
eval_log.csv \# one row per test trial  
README.md \# setup, offline download script, demo steps

### CLAUDE.md starter

\# Wayfarer AI  
Offline, multilingual sighted guide for blind users. Phone streams to
laptop over local hotspot.  
  
\## Rules  
- Everything must run with no internet. No cloud API calls in the
default path.  
- Safety path (fast_loop -\> alerts) never waits on the slow loop or the
LLM.  
- Never output "safe to cross". Report only what is seen.  
- Alerts \> navigation \> answers. Alerts can interrupt speech.  
- Keep each module runnable alone with a \_\_main\_\_ demo.  
- Log every alert and instruction with timestamps to
tests/eval_log.csv.  
  
\## Commands  
- uvicorn server.main:app --host 0.0.0.0 --port 8000  
- Phone: open http://\<laptop-hotspot-ip\>:8000 in Chrome

Note: phone browsers only allow camera access on HTTPS or localhost, so
serve with a self-signed certificate on the hotspot address.

### Risks

| Risk                                | Impact              | Plan                                                    |
|-------------------------------------|---------------------|---------------------------------------------------------|
| Local models too slow on the laptop | Laggy guidance      | Smallest model sizes first; slow loop on keyframes only |
| OCR misses small room numbers       | Wrong door          | Ask the user to step closer; confirm the number twice   |
| Phone camera blocked on HTTP        | No video            | Self-signed HTTPS from step 1                           |
| Alert fatigue                       | Users ignore alerts | Corridor-only alerts, 3 s per-object cooldown           |
| One day is tight                    | Unfinished features | Cut list above; demo one building only                  |

### Prior art and how Wayfarer differs

| Project                                       | What it does                                                                | What Wayfarer adds                                                   |
|-----------------------------------------------|-----------------------------------------------------------------------------|----------------------------------------------------------------------|
| Shepherd (TreeHacks 2026 grand prize)         | Motorised cane, iPhone LiDAR, steers around obstacles, GPS voice navigation | No special hardware; indoor navigation by reading signs; translation |
| Gemma Vision (Gemma 3n Impact Challenge, 1st) | Chest-mounted phone, on-device Gemma 3n assistant, clicker or voice         | Goal-driven navigation to a named room; return trip                  |
| EyeGuide (Lagos)                              | iPhone LiDAR obstacle and person detection, Android version in progress     | Indoor wayfinding, multilingual signs, landmark memory               |
| Biped NOA                                     | Shoulder-worn cameras, obstacle alerts, GPS navigation, scene description   | Phone only, far cheaper, reads and translates signs                  |
| WeWALK Smart Cane 2                           | Smart cane with obstacle detection, navigation, AI assistant                | No cane hardware; indoor room finding offline                        |
