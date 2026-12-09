"""Wayfarer AI edge server: FastAPI app + one WebSocket per phone.

Run:  python -m server.main            (HTTPS on :8443 using certs/cert.pem)
      DEMO_MODE=1 python -m server.main (no ML models)

Wire format on /ws
  phone -> server, binary, 1-byte type prefix:
      0x01 + float64 LE (client ms timestamp) + JPEG   camera frame
      0x02 + WAV (16 kHz mono PCM16)                   tap-to-talk speech
  phone -> server, JSON:
      {"type":"hello","lang":"en"}  {"type":"set_lang","lang":"fr"}
      {"type":"sensors","t":..,"gps":[lat,lon],"heading_deg":84,"steps":312}
      {"type":"user_said","text":"Take me to Room 204","lang":"en"}
      {"type":"played","kind":"alert","frame_t":..,"latency_ms":..}
  server -> phone, JSON:
      {"type":"hb"} every 0.5 s (phone says "Guide lost" after 2 s without one)
      {"type":"alert","kind":"person","side":"left","urgency":2,"say":"Person, left"}
      {"type":"guide","say":"..."}  {"type":"answer","say":"..."}  {"type":"heard","text":"..."}
  server -> phone, binary: 0x03 + priority byte + WAV (only when Piper is enabled)
"""
from __future__ import annotations

import asyncio
import json
import struct
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .alerts import LABELS as ALERT_LANGS
from .alerts import PRIORITY, AlertPolicy, Stillness, phrase, sanitize_speech
from .evallog import log_event
from .fast_loop import FastLoop
from .i18n import describe_detections, lang_of, side_words, t
from .landmarks import LandmarkLog, ReturnTrip, TurnDetector, make_embedder, reverse_route, save_route
from .navigator import Navigator
from .outdoor import DemoWalker, MapStore, OutdoorGuide, choose_or_ask, haversine, search_places
from .outdoor import say as out_say
from .slow_loop import SlowLoop, extract_json, sign_sentence
from .voice import FakeTranscriber, PiperTTS, Transcriber, parse_choice, parse_intent

config.apply_offline_env()

@asynccontextmanager
async def lifespan(_app):
    await preload_models()
    yield


app = FastAPI(title="Wayfarer AI", lifespan=lifespan)

FRAME, AUDIO, TTS = 0x01, 0x02, 0x03

# Separate worker threads, so the safety path never queues behind OCR / the LLM / speech.
FAST_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fast")
SLOW_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="slow")
VOICE_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voice")
EMBED_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="embed")
MODEL_ERRORS: dict[str, str] = {}
SUPPORTED_LANGS = {"en", "fr", "es", "pt", "de", "ar", "yo", "ha", "ig", "sw", "zh", "ja"}

# Shared, lazily loaded models.
_STT: dict = {}
PIPER: dict = {"tts": None}
_EMBED: dict = {}


def embed(jpeg: bytes) -> list[float] | None:
    """Frame embedding for landmark matching. None in DEMO_MODE (fake frames would all 'match')."""
    if config.DEMO_MODE or not jpeg:
        return None
    if "e" not in _EMBED:
        _EMBED["e"] = make_embedder()
    try:
        return _EMBED["e"](jpeg)
    except Exception:
        return None


def transcribe(wav: bytes) -> tuple[str, str, float]:
    if "stt" not in _STT:
        _STT["stt"] = FakeTranscriber() if config.DEMO_MODE else Transcriber()
    return _STT["stt"](wav)


def load_stt() -> None:
    if "stt" not in _STT:
        _STT["stt"] = Transcriber()


def load_piper() -> None:
    if config.PIPER_VOICE:
        PIPER["tts"] = PiperTTS(config.PIPER_VOICE)


MAPS = MapStore(config.MAPS_DIR, include_sample=config.MAP_SAMPLE)
KEEP_EVENTS = {"out_start", "out_reroute", "out_arrived", "out_no_route", "out_reroute_fail"}


class Session:
    """State for one connected phone."""

    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.id = uuid.uuid4().hex[:6]
        self.lang = config.USER_LANG
        self.frame: bytes | None = None       # latest JPEG only (older frames are dropped)
        self.frame_t = 0.0                    # client timestamp (ms) of that frame
        self.frame_seq = 0
        self.frame_event = asyncio.Event()
        self.frames_in = 0
        self.fps = 0.0
        self.sensors: dict = {}
        self.closed = False
        self.send_lock = asyncio.Lock()
        self.fast = FastLoop()
        self.policy = AlertPolicy()
        self.still = Stillness()
        self.fast_error_told = 0.0
        self.last_spoken = ""
        self.slow = SlowLoop()
        self.slow_wake = asyncio.Event()
        self.requests: list[dict] = []        # user questions waiting for the slow loop
        self.last_obs: dict | None = None
        self.announced: dict[str, float] = {}  # sign text -> when it was last spoken
        start_floor = int(config.START_FLOOR) if config.START_FLOOR.strip().lstrip("-").isdigit() else None
        self.nav = Navigator(lang=self.lang, current_floor=start_floor)
        self.log = LandmarkLog()
        self.turns = TurnDetector()
        self.ret: ReturnTrip | None = None
        # outdoor leg
        self.out: OutdoorGuide | None = None   # guide on the map we're standing in (also used for "where am I")
        self.out_choices: list[dict] = []      # "I found 3 places ... say one, two or three"
        self.out_room: str | None = None       # room to find once inside the destination building
        self.out_room_floor: int | None = None
        self.fix: tuple | None = None          # last raw GPS fix (lat, lon, acc, monotonic time)
        self.walker: DemoWalker | None = None
        self.mode: str | None = None           # "outdoor" or "indoor": what "where am I" answers
        if config.DEMO_GPS:
            demo_map = MAPS.for_position(None) if len(MAPS.areas()) == 1 else None
            start = (demo_map.meta.get("demo_start") if demo_map else None)
            if start:
                self.walker = DemoWalker(start, speed=config.DEMO_WALK_SPEED)

    def set_lang(self, lang: str) -> None:
        self.lang = (lang or self.lang)[:5]
        self.nav.lang = self.lang
        if self.ret is not None:
            self.ret.lang = self.lang
        if self.out is not None:
            self.out.lang = self.lang

    async def send_client_phrases(self) -> None:
        """Phrases the phone must say on its own, when the laptop can't be reached ("Guide lost"),
        in the user's language from the i18n table. The phone keeps them for offline use."""
        await self.send({"type": "phrases", "lang": lang_of(self.lang),
                         "phrases": {"guide_lost": t("guide_lost", self.lang)}})

    async def send(self, msg: dict) -> None:
        if self.closed:
            return
        try:
            async with self.send_lock:
                await self.ws.send_text(json.dumps(msg, ensure_ascii=False))
        except Exception:
            self.closed = True

    async def say(self, kind: str, text: str, **extra) -> None:
        """kind: guide | answer. Logged to tests/eval_log.csv."""
        if not text:
            return
        extra_log = extra.pop("log", None) or {}
        text = sanitize_speech(text)
        self.last_spoken = text
        piper = False
        if PIPER["tts"] is not None:
            try:
                wav = await asyncio.get_running_loop().run_in_executor(VOICE_POOL, PIPER["tts"], text)
                async with self.send_lock:
                    await self.ws.send_bytes(bytes([TTS, PRIORITY[kind]]) + wav)
                piper = True
            except Exception as e:
                log_event("error", f"piper: {e}", session=self.id)
        # Template phrases exist in English and French only; tag the text with the language it
        # is really in, so the phone picks a matching voice. Model answers are in the user's language.
        text_lang = extra.pop("text_lang", None) or lang_of(self.lang)
        await self.send({"type": kind, "say": text, "lang": text_lang, "piper": piper, **extra})
        self.nav.note_spoken(time.monotonic())
        if self.out is not None:
            self.out.note_spoken(time.monotonic())
        log_event(kind, text, session=self.id, **extra_log,
                  **({"nav": self.nav.state()} if kind == "guide" and not extra_log else {}))

    async def alert(self, ev: dict, frame_t: float) -> None:
        text = phrase(ev, self.lang)
        self.nav.note_spoken(time.monotonic())
        if self.out is not None:
            self.out.note_spoken(time.monotonic())
        await self.send({"type": "alert", "kind": ev["kind"], "side": ev["side"], "urgency": ev["urgency"],
                         "say": text, "lang": self.lang if self.lang in ALERT_LANGS else "en", "frame_t": frame_t})
        log_event("alert", text, session=self.id, kind=ev["kind"], side=ev["side"],
                  urgency=ev["urgency"])

    # ---- inbound ---------------------------------------------------------
    def on_frame(self, payload: bytes) -> None:
        if len(payload) < 9:
            return
        (self.frame_t,) = struct.unpack("<d", payload[1:9])
        self.frame = payload[9:]
        self.frame_seq += 1
        self.frames_in += 1
        self.frame_event.set()

    async def on_json(self, msg: dict) -> None:
        kind = msg.get("type")
        if kind in ("hello", "set_lang"):
            self.set_lang(msg.get("lang"))
            if kind == "hello":
                await self.send({"type": "status", "demo": config.DEMO_MODE, "models": models_status()})
            await self.send_client_phrases()
        elif kind == "sensors":
            self.sensors = msg
            now = time.monotonic()
            self.still.update(msg.get("steps"), now)
            if self.log.start_steps is None and msg.get("steps") is not None and not self.log.entries:
                self.log.start_steps = msg.get("steps")
            turn = self.turns.update(msg.get("heading_deg"), now)
            if turn and self.nav.active:
                self.add_landmark({"kind": "turn", "label": f"turn {turn}", "turn": turn})
            if self.ret is not None:
                await self.speak_return(self.ret.update(None, None, msg.get("steps"), now, turn=turn))
            gps = msg.get("gps")
            if self.walker is None and isinstance(gps, (list, tuple)) and len(gps) == 2:
                await self.on_gps(float(gps[0]), float(gps[1]), msg.get("gps_acc_m"), msg.get("heading_deg"), now)
            elif self.out is not None and msg.get("heading_deg") is not None and self.walker is None:
                self.out.set_heading(msg.get("heading_deg"))
        elif kind == "user_said":
            await self.on_user_text(msg.get("text", ""), msg.get("lang") or self.lang)
        elif kind == "played":
            log_event("latency", msg.get("kind", ""), session=self.id, latency_ms=msg.get("latency_ms"))

    async def on_user_text(self, text: str, lang: str | None = None) -> None:
        text = (text or "").strip()
        log_event("user", text, session=self.id, lang=lang)
        if not text:
            await self.say("answer", t("heard_nothing", self.lang))
            return
        intent = parse_intent(text)
        if self.out_choices and intent["intent"] not in ("go_to", "go_back", "stop", "set_lang", "help"):
            n = parse_choice(text)
            if n and n <= len(self.out_choices):
                place, self.out_choices = self.out_choices[n - 1], []
                await self.start_outdoor(place)
            else:
                await self.say("answer", out_say("choose_again", self.lang))
            return
        self.out_choices = []
        await self.handle_intent(intent, text)

    async def handle_intent(self, intent: dict, text: str) -> None:
        name = intent["intent"]
        L = self.lang
        if name == "set_lang":
            self.set_lang(intent["lang"])
            await self.send({"type": "lang", "lang": self.lang})
            await self.send_client_phrases()
            await self.say("answer", t("lang_set", self.lang))
        elif name == "help":
            await self.say("answer", t("help", L))
        elif name == "repeat":
            await self.say("answer", self.last_spoken or t("nothing_to_repeat", L))
        elif name == "describe":
            await self.describe()
        elif name == "read_signs":
            self.request_slow("read")
        elif name == "ask":
            if self.slow.vision_ready():
                self.request_slow("ask", intent["question"])
            else:
                await self.say("answer", t("no_vision", L) + " " + self.quick_description())
        elif name == "list_maps":
            names = MAPS.names()
            await self.say("answer", out_say("maps", L, names=", ".join(names)) if names else out_say("maps_none", L))
        elif name in ("go_to", "go_back", "stop", "resume", "where", "save_route", "set_floor", "skip"):
            await self.on_nav_intent(intent, text)
        else:
            await self.say("answer", t("not_understood", L))

    def quick_description(self) -> str:
        """'What's in front of me?' from the fast loop's latest detections (instant)."""
        seen = self.fast.last_seen if time.time() - self.fast.last_seen_t < 2.0 else []
        return describe_detections(seen, self.lang)

    async def describe(self) -> None:
        if self.slow.vision_ready():
            self.request_slow("describe", "What is in front of me? Mention obstacles, doors, people and signs.")
        else:
            await self.say("answer", self.quick_description())

    def request_slow(self, kind: str, question: str | None = None) -> None:
        """Ask the slow loop to look now (a user question jumps the 2.5 s timer)."""
        self.requests.append({"kind": kind, "question": question, "t": time.time()})
        self.slow_wake.set()

    async def answer_request(self, req: dict, obs: dict) -> None:
        L = self.lang
        if req["kind"] == "nav":        # "look now" when navigation starts: the navigator speaks
            return
        if req["kind"] == "read":
            lines = [sign_sentence(s, L) for s in obs["signs"]]
            lines += [t("door_passing", L, seen=d["label"], side=side_words(d["side"], L)).split(".")[0] + "."
                      for d in obs["doors"]]
            for s in obs["signs"]:
                self.announced[s["text"].lower()] = time.time()
            await self.say("answer", " ".join(lines) if lines else t("no_signs", L))
        elif obs.get("answer"):
            log_event("latency", "answer", session=self.id, answer_s=round(time.time() - req["t"], 2))
            await self.say("answer", obs["answer"], text_lang=self.lang)
        elif req["kind"] == "describe":
            await self.say("answer", self.quick_description())
        else:  # free question with no vision model
            await self.say("answer", t("no_vision", L) + " " + self.quick_description())

    async def on_observation(self, obs: dict) -> None:
        """Return trip or navigator first; then any other new sign is read out in the user's language."""
        now = time.time()
        if self.ret is not None:
            emb = await asyncio.get_running_loop().run_in_executor(EMBED_POOL, embed, self.frame)
            await self.speak_return(self.ret.update(obs, emb, self.sensors.get("steps"), time.monotonic()))
            return
        outs = self.nav.update(obs, time.monotonic()) if self.nav.active else []
        for o in outs:
            lm = o.get("landmark") or {}
            if lm.get("kind") == "sign":
                self.announced[lm["label"].lower()] = now
            if lm.get("kind") in ("stairs", "lift"):    # the sign that showed them was just covered
                for s in obs["signs"]:
                    if s.get("place") == lm["kind"]:
                        self.announced[s["text"].lower()] = now
        await self.speak_nav(outs)
        if self.nav.arrived and outs:
            log_event("trip", "arrived", session=self.id, goal=self.nav.goal.chain())
            await self.after_nav_arrival()
        if outs:
            return
        for s in obs["signs"]:
            key = s["text"].lower()
            if now - self.announced.get(key, 0) > 30:
                self.announced[key] = now
                await self.say("guide", sign_sentence(s, self.lang))
                self.add_landmark({"kind": "sign", "label": s["text"], "side": s.get("side"), "arrow": s.get("arrow")})
                break      # one at a time; the next observation brings the rest

    async def speak_nav(self, outs: list[dict]) -> None:
        for o in outs:
            extra = {"vibrate": o["vibrate"]} if o.get("vibrate") else {}
            await self.say("guide", o["say"], **extra)
            if o.get("landmark"):
                self.add_landmark(o["landmark"])

    def add_landmark(self, lm: dict) -> None:
        """Log silently for the return trip. The entry is added now; its frame embedding is
        computed off the event loop and filled in when ready."""
        lm = dict(lm)
        frame = self.frame
        heading, steps = self.sensors.get("heading_deg"), self.sensors.get("steps")
        kind, label = lm.pop("kind"), lm.pop("label")
        entry = self.log.add(kind, label, side=lm.pop("side", None), heading=heading, steps=steps, **lm)
        if not entry:
            return
        log_event("landmark", f"{kind}: {label}", session=self.id, steps_since_prev=entry["steps_since_prev"],
                  heading_deg=heading)
        if frame and not config.DEMO_MODE:
            async def fill():
                emb = await asyncio.get_running_loop().run_in_executor(EMBED_POOL, embed, frame)
                if emb is not None:
                    entry["embedding"] = emb
            asyncio.create_task(fill())

    async def go_back(self) -> None:
        L, now = self.lang, time.monotonic()
        if not self.log.entries:
            await self.say("guide", t("back_none", L))
            await self.describe()
            return
        at_last = self.nav.arrived or not self.nav.active
        self.nav.stop()
        plan = reverse_route(self.log.entries, at_last=at_last, steps_now=self.sensors.get("steps"),
                             start_embedding=self.log.start_embedding)
        self.ret = ReturnTrip(plan, L)
        if self.slow.fake_ocr is not None:
            self.slow.fake_ocr.reverse = True
        log_event("trip", "return started", session=self.id, targets=[p["label"] for p in plan])
        for line in self.ret.start(now, self.sensors.get("steps")):
            await self.say("guide", line)

    async def speak_return(self, lines: list[str]) -> None:
        for line in lines:
            await self.say("guide", line)
        if self.ret is not None and self.ret.done:
            log_event("trip", "return finished", session=self.id)
            self.ret = None
            self.log.start(self.sensors.get("steps"), self.sensors.get("heading_deg"))   # new trip from here
            if self.slow.fake_ocr is not None:
                self.slow.fake_ocr.reverse = False

    async def on_nav_intent(self, intent: dict, text: str) -> None:
        name, now, L = intent["intent"], time.monotonic(), self.lang
        if name == "go_to" and intent.get("query"):
            if await self.outdoor_go_to(intent, text):
                return
            if not (intent.get("room") or intent.get("place") or intent.get("floor") is not None):
                if intent.get("question"):              # "where is my bag?" is not a place on the map
                    await self.handle_intent({"intent": "ask", "question": intent["question"]}, text)
                return
        if name == "go_to":
            self.stop_outdoor()
            self.mode = "indoor"
            self.ret = None
            if not self.log.entries:   # a fresh trip starts here
                frame = self.frame
                emb = await asyncio.get_running_loop().run_in_executor(EMBED_POOL, embed, frame) if frame else None
                self.log.start(self.sensors.get("steps"), self.sensors.get("heading_deg"), emb)
            await self.speak_nav(self.nav.start(intent, now))
            log_event("trip", "navigation started", session=self.id, goal=self.nav.goal.chain())
            self.request_slow("nav")
        elif name == "stop":
            self.nav.stop()
            self.ret = None
            self.stop_outdoor()
            await self.say("answer", t("stopped", L))
        elif name == "go_back":
            await self.go_back()
        elif name == "skip":
            if self.ret is not None:
                await self.speak_return(self.ret.skip(now, self.sensors.get("steps")))
            else:
                await self.say("answer", t("not_navigating", L))
        elif name == "save_route":
            path = await asyncio.get_running_loop().run_in_executor(None, save_route, self.log)
            log_event("trip", f"route saved to {path.name}", session=self.id)
            await self.say("answer", t("route_saved", L))
        elif name == "resume":
            outs = self.nav.resume(now)
            await (self.speak_nav(outs) if outs else self.say("answer", t("not_navigating", L)))
        elif name == "where":
            outdoors = self.mode == "outdoor" or (self.mode is None and not self.nav.active)
            if outdoors and self.outdoor_fix_fresh():
                await self.say("answer", self.out.where())
            else:
                await self.say("answer", self.nav.where())
        elif name == "set_floor":
            self.nav.set_floor(intent["floor"])
            await self.say("answer", ("D'accord, étage {f}." if L == "fr" else "Okay, floor {f}.").format(f=intent["floor"]))
        else:
            await self.say("answer", t("not_understood", L))

    # ---- outdoor leg -------------------------------------------------------
    async def on_gps(self, lat: float, lon: float, acc, heading, now: float) -> None:
        """A GPS fix (from the phone, or the demo walker). Keeps a guide on the map we're in."""
        self.fix = (lat, lon, acc, now)
        omap = MAPS.for_position((lat, lon))
        if omap is None:
            return
        if self.out is None or self.out.map is not omap:
            if self.out is not None and self.out.active:
                return                      # don't swap maps mid-route
            self.out = OutdoorGuide(omap, self.lang, off_route_m=config.OFF_ROUTE_M, arrive_m=config.OUT_ARRIVE_M,
                                    silence_s=config.SILENCE_MAX_S)
        await self.speak_outdoor(self.out.update(lat, lon, acc, now, heading))

    def outdoor_fix_fresh(self) -> bool:
        return self.out is not None and self.fix is not None and time.monotonic() - self.fix[3] < 15

    async def outdoor_go_to(self, intent: dict, text: str) -> bool:
        """'take me to <place>': search the offline map. True if handled here."""
        L = self.lang
        pos = self.out.pos if self.out is not None else None
        omap = self.out.map if self.out is not None else MAPS.for_position(None)
        if omap is None:
            if intent.get("room") or intent.get("place") or intent.get("question"):
                return False             # indoors / a question: let the camera navigator handle it
            await self.say("answer", out_say("no_maps" if not MAPS.areas() else "no_fix", L))
            return True
        if self.out is None:
            self.out = OutdoorGuide(omap, L, off_route_m=config.OFF_ROUTE_M, arrive_m=config.OUT_ARRIVE_M,
                                    silence_s=config.SILENCE_MAX_S)
        results = search_places(intent["query"], omap.places, pos)
        how, places = choose_or_ask(results)
        log_event("outdoor", f"search {intent['query']!r}: {how}", session=self.id,
                  results=[p["names"].get("name", "") for _s, p in results[:3]])
        if how == "none":
            if intent.get("room") or intent.get("place") or intent.get("question"):
                return False
            await self.say("answer", out_say("not_found", L, query=intent["query"]))
            return True
        self.out_room = intent.get("room")
        self.out_room_floor = intent.get("floor")
        if how == "ask":
            self.out_choices = places
            await self.say("answer", self.out.describe_choices(places))
            return True
        await self.start_outdoor(places[0])
        return True

    async def start_outdoor(self, place: dict) -> None:
        self.nav.stop()
        self.ret = None
        if not self.log.entries:
            self.log.start(self.sensors.get("steps"), self.sensors.get("heading_deg"))
        self.mode = "outdoor"
        if self.slow.fake_ocr is not None:
            self.slow.fake_ocr.paused = True
        log_event("trip", "outdoor route started", session=self.id, place=place["names"].get("name", ""),
                  room=self.out_room)
        await self.speak_outdoor(self.out.start(place, time.monotonic()))

    def stop_outdoor(self) -> None:
        if self.slow.fake_ocr is not None:
            self.slow.fake_ocr.paused = False
        if self.out is not None:
            self.out.stop()
        self.out_choices = []
        self.out_room = None

    async def speak_outdoor(self, outs: list[dict]) -> None:
        """Route lines go out as 'guide': hazard alerts still interrupt them on the phone."""
        for o in outs:
            extra = {"vibrate": [200, 100, 200]} if o["event"] == "out_arrived" else {}
            if o["event"] in KEEP_EVENTS:      # the phone says these after an alert instead of dropping them
                extra["keep"] = True
            await self.say("guide", o["text"], log={"step": o["event"]}, **extra)
            if o["event"] == "out_arrived":
                await self.outdoor_arrived(o)

    async def outdoor_arrived(self, o: dict) -> None:
        """Handover: at a building, the camera navigator looks for the entrance, then the room."""
        place = o.get("place") or {}
        log_event("trip", "outdoor arrived", session=self.id, place=place.get("names", {}).get("name", ""))
        if self.slow.fake_ocr is not None:
            self.slow.fake_ocr.paused = False
        if not o.get("building"):
            self.out_room = None
            return
        self.mode = "indoor"
        await self.say("guide", t("handover_building", self.lang), keep=True)
        self.nav.start({"intent": "go_to", "place": "entrance"}, time.monotonic())   # its own line is replaced
        if self.slow.fake_ocr is not None:
            self.slow.fake_ocr.play(self.slow.fake_ocr.ENTRANCE)
        self.request_slow("nav")

    async def after_nav_arrival(self) -> None:
        """At the entrance of the destination building: on to the room that was asked for."""
        if self.nav.goal.place == "entrance" and self.out_room:
            room, floor, self.out_room = self.out_room, self.out_room_floor, None
            await self.say("guide", t("handover_room", self.lang), keep=True)
            intent = {"intent": "go_to", "room": room, **({"floor": floor} if floor is not None else {})}
            await self.speak_nav(self.nav.start(intent, time.monotonic()))
            self.request_slow("nav")
            log_event("trip", "indoor navigation started", session=self.id, goal=self.nav.goal.chain())

    async def on_audio(self, wav: bytes) -> None:
        loop = asyncio.get_running_loop()
        t0 = time.time()
        try:
            text, lang, prob = await loop.run_in_executor(VOICE_POOL, transcribe, wav)
        except Exception as e:
            MODEL_ERRORS["voice"] = str(e)
            log_event("error", f"speech to text: {e}", session=self.id)
            await self.say("answer", t("stt_missing", self.lang))
            return
        await self.send({"type": "heard", "text": text, "lang": lang})
        log_event("heard", text, session=self.id, lang=lang, prob=round(prob, 2), stt_s=round(time.time() - t0, 2))
        # Follow the language the user actually speaks, when the detector is confident.
        if text and lang != self.lang and prob >= 0.9 and len(text.split()) >= 3 and lang in SUPPORTED_LANGS:
            self.set_lang(lang)
            await self.send({"type": "lang", "lang": lang})
            await self.send_client_phrases()
        await self.on_user_text(text, lang)

    # ---- background tasks ------------------------------------------------
    async def slow_task(self) -> None:
        """Understanding loop: OCR + vision model every SLOW_PERIOD_S, or at once on a question."""
        loop = asyncio.get_running_loop()
        while not self.closed:
            try:
                await asyncio.wait_for(self.slow_wake.wait(), timeout=config.SLOW_PERIOD_S)
            except asyncio.TimeoutError:
                pass
            self.slow_wake.clear()
            if self.closed or self.frame is None:
                continue
            req = self.requests.pop(0) if self.requests else None
            if self.requests:
                self.slow_wake.set()
            question = req["question"] if req else None
            obs = await loop.run_in_executor(SLOW_POOL, self.slow.observe, self.frame, self.lang, question,
                                             True)
            self.last_obs = obs
            if obs["signs"] or obs["doors"] or obs.get("answer"):
                log_event("observation", "; ".join(s["text"] for s in obs["signs"]), session=self.id,
                          doors=[d["label"] for d in obs["doors"]], source=obs.get("source"),
                          latency_s=obs.get("latency_s"))
            if req:
                await self.answer_request(req, obs)
            await self.on_observation(obs)

    async def fast_task(self) -> None:
        """Safety loop: always the newest frame, never waits on anything slow."""
        loop = asyncio.get_running_loop()
        seen = 0
        while not self.closed:
            await self.frame_event.wait()
            self.frame_event.clear()
            if self.closed or self.frame is None or self.frame_seq == seen:
                continue
            seen, jpeg, frame_t = self.frame_seq, self.frame, self.frame_t
            try:
                events = await loop.run_in_executor(FAST_POOL, self.fast.process, jpeg, time.time())
            except Exception as e:  # models missing / broken: tell the user once a minute
                MODEL_ERRORS["fast"] = str(e)
                log_event("error", f"fast loop: {e}", session=self.id)
                if time.monotonic() - self.fast_error_told > 60:
                    self.fast_error_told = time.monotonic()
                    await self.say("guide", t("fast_down", self.lang))
                await asyncio.sleep(1.0)
                continue
            now = time.monotonic()
            for ev in self.policy.filter(events, now, self.still.stationary(now)):
                await self.alert(ev, frame_t)

    async def heartbeat(self) -> None:
        """Heartbeat to the phone (its 'Guide lost' watchdog) + the navigator's silence guard."""
        last = time.monotonic()
        status = models_status()
        while not self.closed:
            await asyncio.sleep(0.5)
            await self.send({"type": "hb", "t": time.time()})
            if models_status() != status:          # models finished loading (or failed)
                status = models_status()
                await self.send({"type": "status", "demo": config.DEMO_MODE, "models": status})
            await self.speak_nav(self.nav.tick(time.monotonic()))
            if self.walker is not None:        # demo: fake GPS walk on the sample map
                lat, lon, acc, heading = self.walker.step(0.5, self.out)
                await self.on_gps(lat, lon, acc, heading, time.monotonic())
            if self.out is not None and self.out.active:
                await self.speak_outdoor(self.out.tick(time.monotonic()))
            if self.ret is not None:
                await self.speak_return(self.ret.tick(time.monotonic()))
            if self.nav.wants_llm() and self.slow.ollama is not None and self.slow.ollama.available:
                asyncio.create_task(self.ask_llm())
            now = time.monotonic()
            if now - last >= 2.0:
                self.fps = self.frames_in / (now - last)
                self.frames_in, last = 0, now
                await self.send({"type": "stats", "fps": self.fps})

    async def ask_llm(self) -> None:
        """Rules could not decide: ask the language model to pick from a fixed menu (text only)."""
        prompt = self.nav.llm_prompt()
        loop = asyncio.get_running_loop()
        try:
            reply = await loop.run_in_executor(SLOW_POOL, self.slow.ollama.chat, prompt)
        except Exception as e:
            log_event("error", f"navigator llm: {e}", session=self.id)
            return
        if self.nav.active:
            await self.speak_nav(self.nav.apply_llm_choice(extract_json(reply), time.monotonic()))

    def tasks(self) -> list:
        return [("heartbeat", self.heartbeat), ("fast", self.fast_task), ("slow", self.slow_task)]

    async def guarded(self, name: str, factory) -> None:
        """Run a background loop forever: log and restart it if it crashes."""
        while not self.closed:
            try:
                await factory()
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                import traceback
                traceback.print_exc()
                log_event("error", f"{name} crashed: {e!r}", session=self.id)
                await asyncio.sleep(0.5)


def models_status() -> str:
    if config.DEMO_MODE:
        return "fake models"
    parts = [FastLoop.models_status(), "OCR" if "ocr" in SlowLoop._shared else "no OCR"]
    ol = SlowLoop._shared.get("ollama")
    if ol is not None and ol.available:
        parts.append(f"{ol.model}{'' if ol.vision else ' (no vision)'}")
    if "stt" in _STT:
        parts.append("STT")
    return " + ".join(parts) + ("" if not MODEL_ERRORS else " | not loaded: " + ", ".join(MODEL_ERRORS))


async def preload_models() -> None:
    """Load the heavy models in the background so the first frame isn't slow."""
    if config.DEMO_MODE:
        return
    loop = asyncio.get_running_loop()

    async def load(name, fn, pool):
        try:
            info = await loop.run_in_executor(pool, fn)
            print(f"[models] {name} ready" + (f": {info}" if isinstance(info, str) else ""))
        except Exception as e:
            MODEL_ERRORS[name] = str(e)
            print(f"[models] {name} FAILED: {e}")
    asyncio.create_task(load("fast loop", FastLoop.load_models, FAST_POOL))
    asyncio.create_task(load("speech to text", load_stt, VOICE_POOL))
    asyncio.create_task(load("ocr", SlowLoop.load_models, SLOW_POOL))
    asyncio.create_task(load("vision model", SlowLoop.warm_up_vlm, SLOW_POOL))
    if config.PIPER_VOICE:
        asyncio.create_task(load("piper", load_piper, VOICE_POOL))


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    s = Session(ws)
    log_event("trip", "connected", session=s.id)
    tasks = [asyncio.create_task(s.guarded(n, f)) for n, f in s.tasks()]
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            data = msg.get("bytes")
            if data:
                if data[0] == FRAME:
                    s.on_frame(data)
                elif data[0] == AUDIO:
                    asyncio.create_task(s.on_audio(data[1:]))
            elif msg.get("text"):
                try:
                    await s.on_json(json.loads(msg["text"]))
                except json.JSONDecodeError:
                    pass
    except WebSocketDisconnect:
        pass
    finally:
        s.closed = True
        s.frame_event.set()
        for task in tasks:
            task.cancel()
        log_event("trip", "disconnected", session=s.id)


@app.get("/")
async def index():
    return FileResponse(config.CLIENT_DIR / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/health")
async def health():
    return {"ok": True, "demo": config.DEMO_MODE}


app.mount("/", StaticFiles(directory=config.CLIENT_DIR), name="client")


def run() -> None:
    import uvicorn
    cert, key = config.CERT_DIR / "cert.pem", config.CERT_DIR / "key.pem"
    ssl = {}
    if cert.exists() and key.exists():
        ssl = {"ssl_certfile": str(cert), "ssl_keyfile": str(key)}
        scheme = "https"
    else:
        print("WARNING: no certificate in certs/. Run:  python scripts/make_cert.py\n"
              "Serving plain HTTP: the phone camera will NOT work except on localhost.")
        scheme = "http"
    print(f"Wayfarer AI {'(DEMO_MODE) ' if config.DEMO_MODE else ''}is starting. Open one of these on the phone:")
    try:
        import sys
        sys.path.insert(0, str(config.ROOT / "scripts"))
        from make_cert import local_ips
        ips = [ip for ip in dict.fromkeys(["192.168.137.1"] + local_ips()) if not ip.startswith("127.")]
    except Exception:
        ips = ["<laptop-ip>"]
    for ip in ips:
        print(f"    {scheme}://{ip}:{config.PORT}" + ("   (Windows Mobile Hotspot)" if ip == "192.168.137.1" else ""))
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="warning", **ssl)


if __name__ == "__main__":
    run()
