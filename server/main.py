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

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .evallog import log_event

config.apply_offline_env()

app = FastAPI(title="Wayfarer AI")

FRAME, AUDIO, TTS = 0x01, 0x02, 0x03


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
        await self.send({"type": kind, "say": text, "lang": self.lang, **extra})
        log_event(kind, text, session=self.id)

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
            self.lang = (msg.get("lang") or self.lang)[:5]
            if kind == "hello":
                await self.send({"type": "status", "demo": config.DEMO_MODE, "models": ""})
        elif kind == "sensors":
            self.sensors = msg
        elif kind == "user_said":
            await self.on_user_text(msg.get("text", ""), msg.get("lang") or self.lang)
        elif kind == "played":
            log_event("latency", msg.get("kind", ""), session=self.id, latency_ms=msg.get("latency_ms"))

    async def on_user_text(self, text: str, lang: str) -> None:
        log_event("user", text, session=self.id, lang=lang)
        await self.say("answer", f"I heard: {text}")

    async def on_audio(self, wav: bytes) -> None:
        await self.say("answer", "Speech recognition is not set up yet.")

    # ---- background tasks ------------------------------------------------
    async def heartbeat(self) -> None:
        last = time.monotonic()
        while not self.closed:
            await asyncio.sleep(0.5)
            await self.send({"type": "hb", "t": time.time()})
            now = time.monotonic()
            if now - last >= 2.0:
                self.fps = self.frames_in / (now - last)
                self.frames_in, last = 0, now
                await self.send({"type": "stats", "fps": self.fps})

    def tasks(self) -> list:
        return [self.heartbeat()]


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    s = Session(ws)
    log_event("trip", "connected", session=s.id)
    tasks = [asyncio.create_task(c) for c in s.tasks()]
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
        for t in tasks:
            t.cancel()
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
    print(f"Wayfarer AI {'(DEMO_MODE) ' if config.DEMO_MODE else ''}on {scheme}://<laptop-ip>:{config.PORT}")
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="warning", **ssl)


if __name__ == "__main__":
    run()
