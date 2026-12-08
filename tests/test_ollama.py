"""SlowLoop against a fake Ollama HTTP server: vision model, text-only fallback, server down."""
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from PIL import Image

from server import slow_loop as sl


def _jpeg():
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (128, 128, 128)).save(buf, "JPEG")
    return buf.getvalue()


class FakeOllama(BaseHTTPRequestHandler):
    caps = ["completion", "vision"]
    seen: list = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.seen.append((self.path, body))
        if self.path == "/api/show":
            out = {"capabilities": FakeOllama.caps, "details": {}}
        else:
            msg = body["messages"][0]
            if "images" in msg:
                content = json.dumps({"signs": [{"text": "Sortie", "lang": "fr", "meaning": "Exit", "arrow": "right"}],
                                      "doors": [{"label": "204", "side": "right", "approx_m": 3}],
                                      "stairs": {"seen": False}, "answer": "Yes, one person at the desk."})
            else:
                content = json.dumps({"signs": [{"text": "Sortie", "lang": "fr", "meaning": "Way out"}]})
            out = {"message": {"role": "assistant", "content": content}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture()
def fake_ollama():
    srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    FakeOllama.seen = []
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _loop(url, monkeypatch):
    monkeypatch.setitem(sl.SlowLoop._shared, "ocr",
                        lambda img: [{"text": "Sortie", "box": (300, 50, 420, 80), "conf": 0.9}])
    loop = sl.SlowLoop(demo=False)
    loop.ollama = sl.Ollama(url=url, model="gemma3:4b", timeout=5)
    return loop


def test_vision_model_answers_and_merges(fake_ollama, monkeypatch):
    FakeOllama.caps = ["completion", "vision"]
    loop = _loop(fake_ollama, monkeypatch)
    obs = loop.observe(_jpeg(), "en", question="Is anyone at the desk?")
    assert obs["source"] == "ocr+vlm"
    assert obs["answer"] == "Yes, one person at the desk."
    assert obs["doors"][0]["label"] == "204"
    assert obs["signs"][0]["meaning"] == "Exit"
    chat = [b for p, b in FakeOllama.seen if p == "/api/chat"][0]
    assert chat["model"] == "gemma3:4b" and "images" in chat["messages"][0]
    assert loop.vision_ready()


def test_text_only_model_falls_back_to_ocr_translation(fake_ollama, monkeypatch):
    FakeOllama.caps = ["completion"]
    loop = _loop(fake_ollama, monkeypatch)
    obs = loop.observe(_jpeg(), "en")
    assert obs["source"] == "ocr+llm"
    assert obs["signs"][0]["meaning"] == "Way out"
    chats = [b for p, b in FakeOllama.seen if p == "/api/chat"]
    assert chats and all("images" not in b["messages"][0] for b in chats)
    assert not loop.vision_ready()


def test_ollama_down_gives_ocr_only(monkeypatch):
    loop = _loop("http://127.0.0.1:9", monkeypatch)
    obs = loop.observe(_jpeg(), "en")
    assert obs["source"] == "ocr"
    assert obs["signs"][0]["meaning"] == "exit"     # offline phrasebook
