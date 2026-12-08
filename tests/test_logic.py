"""Unit tests for all pure logic (no models, no network, no I/O)."""
import numpy as np
import pytest

from server import alerts, fast_loop as fl

W, H = 640, 480


# ---------------------------------------------------------------- corridor / geometry
def test_side_of_thirds():
    assert fl.side_of(50, W) == "left"
    assert fl.side_of(320, W) == "centre"
    assert fl.side_of(600, W) == "right"


def test_corridor_bounds_centre_third():
    x0, x1 = fl.corridor_bounds(W, 1 / 3)
    assert x0 == pytest.approx(W / 3) and x1 == pytest.approx(2 * W / 3)


def test_corridor_overlap_and_in_corridor():
    assert fl.corridor_overlap((0, 0, 100, 100), W) == 0
    assert fl.corridor_overlap((0, 0, W, H), W) == pytest.approx(1.0)
    assert fl.in_corridor((300, 100, 340, 400), W)
    assert not fl.in_corridor((10, 100, 150, 400), W)
    assert not fl.in_corridor((200, 0, 220, 100), W)   # just left of the corridor


def test_head_level_band():
    assert fl.is_head_level((280, 0, 360, 100), H)          # hanging at the top
    assert not fl.is_head_level((280, 0, 360, 470), H)      # reaches the floor (a pole / person)
    assert not fl.is_head_level((280, 250, 360, 400), H)    # low object


def test_iou():
    assert fl.box_iou((0, 0, 10, 10), (0, 0, 10, 10)) == pytest.approx(1)
    assert fl.box_iou((0, 0, 10, 10), (20, 20, 30, 30)) == 0
    assert fl.box_iou((0, 0, 10, 10), (5, 0, 15, 10)) == pytest.approx(50 / 150)


# ---------------------------------------------------------------- depth
def _floor_disp(h=120, w=160):
    """Floor only: disparity increases towards the bottom of the frame."""
    return (np.linspace(0.2, 1.0, h)[:, None] * np.ones((1, w))).astype(np.float32)


def test_depth_clear_corridor_no_hazard():
    assert fl.depth_hazards(_floor_disp()) == []


def test_depth_head_level_object():
    d = _floor_disp()
    d[0:25, 70:90] = 1.2
    ev = fl.depth_hazards(d)
    assert [e["kind"] for e in ev] == ["head"]
    assert ev[0]["urgency"] == 3


def test_depth_mid_obstacle():
    d = _floor_disp()
    d[40:80, 60:100] = 1.1
    assert [e["kind"] for e in fl.depth_hazards(d)] == ["obstacle"]


def test_depth_object_outside_corridor_ignored():
    d = _floor_disp()
    d[0:80, 0:40] = 2.0      # close wall on the far left
    assert fl.depth_hazards(d) == []


def test_depth_far_object_ignored():
    d = _floor_disp()
    d[40:80, 60:100] = 0.5    # in the corridor but further than the floor reference
    assert fl.depth_hazards(d) == []


def test_depth_degenerate_inputs():
    assert fl.depth_hazards(np.zeros((50, 50), np.float32)) == []
    assert fl.depth_hazards(np.zeros((0, 0), np.float32)) == []


def test_box_closeness():
    d = _floor_disp()
    d[40:80, 60:100] = 1.1
    close = fl.box_closeness(d, (240, 160, 400, 320), W, H)
    assert close is not None and close >= 1.0
    far = fl.box_closeness(_floor_disp(), (240, 0, 400, 80), W, H)
    assert far < 0.5
    assert fl.box_closeness(None, (0, 0, 1, 1), W, H) is None


# ---------------------------------------------------------------- tracker
def _grow(tracker, cls="person", cx=320, steps=10, dt=0.125, s0=40, ds=8, t0=0.0):
    out = None
    for i in range(steps):
        s = s0 + ds * i
        out = tracker.update([{"cls": cls, "box": (cx - s, 240 - s, cx + s, 240 + s)}], t0 + i * dt)
    return out


def test_tracker_keeps_identity_and_flags_approaching():
    tr = fl.IoUTracker()
    out = _grow(tr)
    assert len(tr.tracks) == 1
    assert out[0][1].approaching()


def test_tracker_static_box_not_approaching():
    tr = fl.IoUTracker()
    out = _grow(tr, ds=0)
    assert not out[0][1].approaching()
    assert out[0][1].growth_rate() == pytest.approx(0, abs=1e-6)


def test_tracker_receding_not_approaching():
    tr = fl.IoUTracker()
    out = _grow(tr, s0=120, ds=-8)
    assert not out[0][1].approaching()


def test_tracker_new_track_for_far_box_and_expiry():
    tr = fl.IoUTracker(max_age=0.5)
    tr.update([{"cls": "person", "box": (0, 0, 50, 50)}], 0.0)
    tr.update([{"cls": "person", "box": (400, 400, 450, 450)}], 0.1)
    assert len(tr.tracks) == 2
    tr.update([], 2.0)
    assert len(tr.tracks) == 0


def test_tracker_does_not_match_different_class():
    tr = fl.IoUTracker()
    tr.update([{"cls": "person", "box": (0, 0, 50, 50)}], 0.0)
    tr.update([{"cls": "chair", "box": (0, 0, 50, 50)}], 0.1)
    assert len(tr.tracks) == 2


def test_tracker_needs_enough_history():
    tr = fl.IoUTracker()
    out = _grow(tr, steps=2)
    assert out[0][1].growth_rate() == 0.0


# ---------------------------------------------------------------- hazard decisions
def test_hazard_person_approaching_from_left():
    tr = fl.IoUTracker()
    out = None
    for i in range(10):
        s = 40 + 10 * i
        out = tr.update([{"cls": "person", "box": (200 - s, 240 - s, 200 + s, 470)}], i * 0.125)
    ev = fl.hazards_from_frame(out, None, W, H)
    assert ev and ev[0]["kind"] == "person" and ev[0]["approaching"] and ev[0]["side"] == "left"


def test_hazard_chair_in_corridor_near():
    tr = fl.IoUTracker()
    out = tr.update([{"cls": "chair", "box": (250, 150, 390, 470)}], 0.0)
    ev = fl.hazards_from_frame(out, None, W, H)
    assert ev[0]["kind"] == "chair" and ev[0]["side"] == "centre" and ev[0]["urgency"] == 2


def test_hazard_small_far_chair_ignored():
    tr = fl.IoUTracker()
    out = tr.update([{"cls": "chair", "box": (300, 200, 340, 260)}], 0.0)
    assert fl.hazards_from_frame(out, None, W, H) == []


def test_hazard_chair_outside_corridor_ignored():
    tr = fl.IoUTracker()
    out = tr.update([{"cls": "chair", "box": (0, 100, 150, 470)}], 0.0)
    assert fl.hazards_from_frame(out, None, W, H) == []


def test_hazard_hanging_bag_is_head_level():
    tr = fl.IoUTracker()
    out = tr.update([{"cls": "backpack", "box": (280, 0, 360, 100)}], 0.0)
    ev = fl.hazards_from_frame(out, None, W, H)
    assert ev[0]["kind"] == "head" and ev[0]["urgency"] == 3


def test_hazard_vehicle_approaching_anywhere():
    tr = fl.IoUTracker()
    out = None
    for i in range(10):
        s = 20 + 6 * i
        out = tr.update([{"cls": "car", "box": (600 - 2 * s, 260 - s, 638, 260 + s)}], i * 0.125)
    ev = fl.hazards_from_frame(out, None, W, H)
    assert ev[0]["kind"] == "car" and ev[0]["approaching"] and ev[0]["side"] == "right"


def test_hazard_parked_car_no_alert():
    tr = fl.IoUTracker()
    out = None
    for i in range(10):
        out = tr.update([{"cls": "car", "box": (500, 200, 630, 300)}], i * 0.125)
    assert fl.hazards_from_frame(out, None, W, H) == []


def test_hazard_irrelevant_class_ignored():
    tr = fl.IoUTracker()
    out = tr.update([{"cls": "cup", "box": (250, 150, 390, 470)}], 0.0)
    assert fl.hazards_from_frame(out, None, W, H) == []


def test_hazard_depth_obstacle_deduplicated_with_named_object():
    d = _floor_disp()
    d[40:80, 60:100] = 1.1
    tr = fl.IoUTracker()
    out = tr.update([{"cls": "chair", "box": (250, 150, 390, 470)}], 0.0)
    kinds = [e["kind"] for e in fl.hazards_from_frame(out, d, W, H)]
    assert "chair" in kinds and "obstacle" not in kinds


def test_hazard_depth_only_obstacle():
    d = _floor_disp()
    d[40:80, 60:100] = 1.1
    kinds = [e["kind"] for e in fl.hazards_from_frame([], d, W, H)]
    assert kinds == ["obstacle"]


def test_fake_models_cycle_produce_alerts():
    loop = fl.FastLoop(demo=True)
    loop.fake.t0 = 0.0
    kinds = set()
    for i in range(int(30 / 0.125)):
        for e in loop.process(b"", t=i * 0.125):
            kinds.add(e["kind"])
    assert {"person", "chair", "head", "car"} <= kinds


# ---------------------------------------------------------------- alert player
def test_cooldown_one_alert_per_object_per_3s():
    cd = alerts.Cooldown(3.0)
    assert cd.allow("a", 0.0)
    assert not cd.allow("a", 2.9)
    assert cd.allow("b", 2.9)
    assert cd.allow("a", 3.0)


def test_policy_cooldown_and_most_urgent_first():
    pol = alerts.AlertPolicy(cooldown_s=3.0)
    low = {"kind": "chair", "side": "centre", "urgency": 2, "key": "t1", "approaching": False}
    high = {"kind": "car", "side": "right", "urgency": 3, "key": "t2", "approaching": True}
    assert pol.filter([low, high], 0.0) == [high]
    assert pol.filter([low, high], 0.1) == [low]     # next frame: the other one
    assert pol.filter([low, high], 1.0) == []
    assert pol.filter([low, high], 3.2) == [high]


def test_policy_mutes_minor_when_stationary():
    pol = alerts.AlertPolicy()
    chair = {"kind": "chair", "side": "centre", "urgency": 2, "key": "t1", "approaching": False}
    person = {"kind": "person", "side": "left", "urgency": 2, "key": "t2", "approaching": True}
    assert pol.filter([chair], 0.0, stationary=True) == []
    assert pol.filter([person], 0.0, stationary=True) == [person]


def test_policy_same_kind_side_shares_cooldown():
    pol = alerts.AlertPolicy()
    a = {"kind": "head", "side": "centre", "urgency": 3, "key": "depth_head", "approaching": False}
    b = {"kind": "head", "side": "centre", "urgency": 3, "key": "trk9", "approaching": False}
    assert pol.filter([a], 0.0) == [a]
    assert pol.filter([b], 0.5) == []


def test_stillness():
    st = alerts.Stillness(after_s=4.0)
    assert not st.stationary(0.0)        # unknown -> walking
    st.update(10, 0.0)
    st.update(10, 3.0)
    assert not st.stationary(3.0)
    assert st.stationary(4.5)
    st.update(12, 5.0)
    assert not st.stationary(5.5)


def test_phrases_short_and_localised():
    ev = {"kind": "person", "side": "left", "approaching": True}
    assert alerts.phrase(ev) == "Person approaching, left"
    assert alerts.phrase({"kind": "chair", "side": "centre"}) == "Chair ahead"
    assert alerts.phrase({"kind": "head", "side": "centre"}) == "Head-level obstacle ahead"
    assert alerts.phrase({"kind": "car", "side": "right", "approaching": True}, "fr") == "Voiture approche, à droite"
    assert alerts.phrase({"kind": "mystery", "side": "right"}) == "Obstacle, right"
    assert alerts.phrase(ev, "xx") == "Person approaching, left"   # unknown language -> English
    for e in ({"kind": "person", "side": "left", "approaching": True}, {"kind": "chair", "side": "right"}):
        assert 2 <= len(alerts.phrase(e).replace(",", "").split()) <= 4


@pytest.mark.parametrize("text", [
    "It is safe to cross.", "You can go, it's safe to cross now", "The road is clear to cross.",
    "All clear to walk across", "Vous pouvez traverser maintenant."])
def test_never_says_safe_to_cross(text):
    out = alerts.sanitize_speech(text).lower()
    assert "safe to cross" not in out.replace("when it is safe to cross", "")
    assert "clear to" not in out and "vous pouvez traverser" not in out


def test_sanitize_leaves_normal_speech():
    s = "Car approaching from the left. No vehicles visible on the right."
    assert alerts.sanitize_speech(s) == s


# ---------------------------------------------------------------- voice: numbers + intents
from server import i18n, voice  # noqa: E402


@pytest.mark.parametrize("spoken,expected", [
    ("room two oh four", "room 204"),
    ("two hundred and four", "204"),
    ("room twenty one", "room 21"),
    ("room one twenty", "room 120"),
    ("deux cent quatre", "204"),
    ("go to the toilet", "go to the toilet"),
    ("is anyone there", "is anyone there"),
])
def test_words_to_digits(spoken, expected):
    assert voice.words_to_digits(spoken) == expected


@pytest.mark.parametrize("text,room", [
    ("Take me to Room 204", "204"), ("room two oh four", "204"), ("Salle 312 s'il vous plaît", "312"),
    ("take me to room B12", "B12"), ("office 2.04", "2.04"), ("take me to 305", "305"),
    ("Lab 3", "3"), ("what's in front of me", None),
])
def test_parse_room(text, room):
    assert voice.parse_room(text) == room


@pytest.mark.parametrize("text,floor", [
    ("go to floor 2", 2), ("second floor", 2), ("the 3rd floor", 3), ("ground floor", 0),
    ("étage 4", 4), ("deuxième étage", 2), ("room 204", None),
])
def test_parse_floor(text, floor):
    assert voice.parse_floor(text) == floor


@pytest.mark.parametrize("text,intent,extra", [
    ("Take me to Room 204", "go_to", {"room": "204"}),
    ("Wayfarer, take me to room two oh four", "go_to", {"room": "204"}),
    ("Emmène-moi à la salle 312", "go_to", {"room": "312"}),
    ("Room 204", "go_to", {"room": "204"}),
    ("go to the second floor", "go_to", {"floor": 2}),
    ("where are the toilets?", "go_to", {"place": "toilet"}),
    ("Où sont les toilettes ?", "go_to", {"place": "toilet"}),
    ("find the lift", "go_to", {"place": "lift"}),
    ("take me to the exit", "go_to", {"place": "exit"}),
    ("What's in front of me?", "describe", {}),
    ("what do you see", "describe", {}),
    ("Qu'est-ce qu'il y a devant moi ?", "describe", {}),
    ("Is anyone at the desk?", "ask", {}),
    ("Take me back the way we came", "go_back", {}),
    ("Ramène-moi", "go_back", {}),
    ("stop", "stop", {}),
    ("Stop!", "stop", {}),
    ("carry on", "resume", {}),
    ("read the sign", "read_signs", {}),
    ("what does the sign say", "read_signs", {}),
    ("where am I", "where", {}),
    ("say that again", "repeat", {}),
    ("speak French", "set_lang", {"lang": "fr"}),
    ("help", "help", {}),
    ("save this route", "save_route", {}),
    ("banana", "unknown", {}),
    ("", "unknown", {}),
])
def test_parse_intent(text, intent, extra):
    got = voice.parse_intent(text)
    assert got["intent"] == intent, got
    for k, v in extra.items():
        assert got[k] == v


def test_stop_inside_long_sentence_is_not_stop():
    assert voice.parse_intent("take me to the bus stop on floor 2")["intent"] == "go_to"


def test_wav_roundtrip_and_resample():
    import io as _io
    import wave as _wave
    sig = (np.sin(np.linspace(0, 100, 8000)) * 10000).astype("<i2")
    buf = _io.BytesIO()
    with _wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(sig.tobytes())
    a, rate = voice.wav_to_float32(buf.getvalue())
    assert rate == 8000 and a.shape == (8000,) and abs(a).max() <= 1.0
    assert voice.resample(a, 8000, 16000).shape == (16000,)


def test_fake_transcriber_cycles():
    ft = voice.FakeTranscriber()
    first = ft(b"")[0]
    assert first == "Take me to Room 204"
    assert ft(b"")[0] != first


# ---------------------------------------------------------------- i18n
def test_describe_detections():
    seen = [{"cls": "person", "side": "left"}, {"cls": "person", "side": "left"}, {"cls": "chair", "side": "centre"}]
    s = i18n.describe_detections(seen)
    assert s == "I can see a chair straight ahead and 2 people on your left."
    assert i18n.describe_detections([]) == "I don't see anything close in front of you."
    assert i18n.describe_detections(seen, "fr").startswith("Je vois une chaise droit devant")


def test_i18n_fallback_to_english():
    assert i18n.t("keep_going", "zz") == "Keep going straight."
    assert i18n.t("keep_going", "fr") == "Continuez tout droit."
    assert i18n.t("door_target", "en", room="204", side="on your right", dist="") == \
        "Room 204 is the next door on your right."
