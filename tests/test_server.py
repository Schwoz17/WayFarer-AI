"""End-to-end WebSocket test in DEMO_MODE (no models)."""
import json
import struct
import time

import pytest

pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from server import main  # noqa: E402


def _frame():
    return bytes([1]) + struct.pack("<d", time.time() * 1000) + b"\xff\xd8fakejpeg"


def _recv_until(ws, pred, limit=200):
    for _ in range(limit):
        m = json.loads(ws.receive_text())
        if pred(m):
            return m
    raise AssertionError("message not received")


def test_ws_describe_and_heartbeat():
    with TestClient(main.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "hello", "lang": "en"}))
        st = _recv_until(ws, lambda m: m["type"] == "status")
        assert st["demo"] is True
        ws.send_bytes(_frame())
        ws.send_text(json.dumps({"type": "user_said", "text": "What's in front of me?"}))
        ans = _recv_until(ws, lambda m: m["type"] == "answer")
        assert ans["say"]
        _recv_until(ws, lambda m: m["type"] == "hb")


def test_ws_audio_goes_through_fake_stt():
    with TestClient(main.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "hello", "lang": "en"}))
        ws.send_bytes(bytes([2]) + b"RIFF....fake wav")
        heard = _recv_until(ws, lambda m: m["type"] == "heard")
        assert heard["text"]


def test_index_served():
    with TestClient(main.app) as c:
        r = c.get("/")
        assert r.status_code == 200 and "Wayfarer" in r.text
        assert c.get("/app.js").status_code == 200


def test_ws_navigation_demo_walk_arrives(monkeypatch):
    from server import config
    monkeypatch.setattr(config, "SLOW_PERIOD_S", 0.05)
    with TestClient(main.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "hello", "lang": "en"}))
        # Command first: the slow loop does nothing until the first frame arrives.
        ws.send_text(json.dumps({"type": "user_said", "text": "Take me to Room 204"}))
        ws.send_bytes(_frame())
        guides = []
        for _ in range(400):
            m = json.loads(ws.receive_text())
            if m["type"] == "guide":
                guides.append(m["say"])
                if m["say"].startswith("You're at room 204"):
                    break
            if m["type"] == "hb":
                ws.send_bytes(_frame())
        assert guides[0].startswith("Okay, going to room 204")
        assert guides[-1] == "You're at room 204. The door is on your right."
        ws.send_text(json.dumps({"type": "user_said", "text": "where am I"}))
        ans = _recv_until(ws, lambda m: m["type"] == "answer")
        assert "floor 2" in ans["say"]


def test_ws_there_and_back(monkeypatch):
    """Demo trip to Room 204, then 'take me back' retraces the logged landmarks."""
    from server import config
    monkeypatch.setattr(config, "SLOW_PERIOD_S", 0.05)
    with TestClient(main.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "hello", "lang": "en"}))
        # Command first: the slow loop does nothing until the first frame arrives.
        ws.send_text(json.dumps({"type": "user_said", "text": "Take me to Room 204"}))
        ws.send_bytes(_frame())
        _recv_until(ws, lambda m: m["type"] == "guide" and m["say"].startswith("You're at room 204"), limit=600)
        ws.send_text(json.dumps({"type": "user_said", "text": "Take me back"}))
        start = _recv_until(ws, lambda m: m["type"] == "guide" and "taking you back" in m["say"])
        assert "stairs on your right, going down" in start["say"] or "stairs" in start["say"]
        said = []
        for _ in range(600):
            m = json.loads(ws.receive_text())
            if m["type"] == "hb":
                ws.send_bytes(_frame())
            if m["type"] == "guide":
                said.append(m["say"])
                if "last landmark" in m["say"] or "back at the start" in m["say"]:
                    break
        assert any(s.startswith("Stairs on your right, going down. Confirmed.") for s in said), said
        assert any("Salles 200-220" in s and "Confirmed" in s for s in said), said


def test_ws_navigation_start_has_no_stray_answer(monkeypatch):
    from server import config
    monkeypatch.setattr(config, "SLOW_PERIOD_S", 0.05)
    with TestClient(main.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "hello", "lang": "en"}))
        # Command first: the slow loop does nothing until the first frame arrives.
        ws.send_text(json.dumps({"type": "user_said", "text": "Take me to Room 204"}))
        ws.send_bytes(_frame())
        msgs = [json.loads(ws.receive_text()) for _ in range(8)]
        assert not [m for m in msgs if m["type"] == "answer"]


def test_ws_unsupported_language_tags_english_templates():
    with TestClient(main.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "hello", "lang": "yo"}))
        ws.send_text(json.dumps({"type": "user_said", "text": "help"}))
        ans = _recv_until(ws, lambda m: m["type"] == "answer")
        assert ans["lang"] == "en" and ans["say"].startswith("You can say")
        ws.send_text(json.dumps({"type": "set_lang", "lang": "fr"}))
        ws.send_text(json.dumps({"type": "user_said", "text": "aide"}))
        ans = _recv_until(ws, lambda m: m["type"] == "answer")
        assert ans["lang"] == "fr" and ans["say"].startswith("Dites")


def test_ws_outdoor_demo_walk_hands_over_to_room(monkeypatch):
    """Demo GPS walk on the sample map: route, a missed turn and re-route, arrival at the
    building, entrance found by the camera navigator, then indoor room finding."""
    from server import config
    monkeypatch.setattr(config, "SLOW_PERIOD_S", 0.05)
    monkeypatch.setattr(config, "DEMO_WALK_SPEED", 40.0)
    with TestClient(main.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "hello", "lang": "en"}))
        _recv_until(ws, lambda m: m["type"] == "hb")
        ws.send_text(json.dumps({"type": "user_said", "text": "where am I"}))
        ans = _recv_until(ws, lambda m: m["type"] == "answer")
        assert "Main Road" in ans["say"] and "Campus Gate Bus Stop" in ans["say"]
        ws.send_text(json.dumps({"type": "user_said", "text": "Take me to room 204 in the Main Library"}))
        ws.send_bytes(_frame())
        guides = []
        for _ in range(3000):
            m = json.loads(ws.receive_text())
            if m["type"] == "guide":
                guides.append(m["say"])
                if m["say"].startswith("You're at room 204"):
                    break
            if m["type"] == "hb":
                ws.send_bytes(_frame())
        text = "\n".join(guides)
        assert guides[0].startswith("Okay, going to Main Library"), guides[0]
        assert "You're off the route. Finding a new way." in text
        assert "You've arrived" in text
        i = guides.index("You're at the building. Looking for the entrance.")
        j = guides.index("We're at the entrance.")
        assert i < j
        assert guides[-1].startswith("You're at room 204")
        assert not any("safe to cross" in g.lower() for g in guides)


def test_ws_outdoor_ambiguous_place_asks_then_choice():
    with TestClient(main.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "hello", "lang": "en"}))
        _recv_until(ws, lambda m: m["type"] == "hb")
        ws.send_text(json.dumps({"type": "user_said", "text": "take me to engineering"}))
        ans = _recv_until(ws, lambda m: m["type"] == "answer")
        assert ans["say"].startswith("I found 2 places") and "Say one, two or three" in ans["say"]
        ws.send_text(json.dumps({"type": "user_said", "text": "the second one"}))
        g = _recv_until(ws, lambda m: m["type"] == "guide")
        assert g["say"].startswith("Okay, going to Engineering Annex")
        ws.send_text(json.dumps({"type": "user_said", "text": "list maps"}))
        ans = _recv_until(ws, lambda m: m["type"] == "answer")
        assert "Wayfarer Sample Campus" in ans["say"]


def test_ws_sends_translated_guide_lost_phrase():
    with TestClient(main.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "hello", "lang": "fr"}))
        m = _recv_until(ws, lambda m: m["type"] == "phrases")
        assert m["lang"] == "fr" and m["phrases"]["guide_lost"] == "Guide perdu, arrêtez-vous."
        ws.send_text(json.dumps({"type": "set_lang", "lang": "en"}))
        m = _recv_until(ws, lambda m: m["type"] == "phrases")
        assert m["phrases"]["guide_lost"] == "Guide lost, please stop."
