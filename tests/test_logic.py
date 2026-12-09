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
    assert alerts.phrase({"kind": "person", "side": "centre", "approaching": True}) == "Person approaching ahead"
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


# ---------------------------------------------------------------- slow loop parsing
from server import slow_loop as sl  # noqa: E402


@pytest.mark.parametrize("text,rooms", [
    ("Room 204", ["204"]), ("204", ["204"]), ("Salle 312", ["312"]), ("B12", ["B12"]),
    ("Rooms 200-220", []), ("Toilettes", []), ("Office 2B", ["2B"]), ("Exit", []),
])
def test_parse_room_numbers(text, rooms):
    assert sl.parse_room_numbers(text) == rooms


@pytest.mark.parametrize("text,rng", [
    ("Rooms 200 to 220", (200, 220)), ("Salles 200-220", (200, 220)), ("200–220 →", (200, 220)),
    ("Raum 310 bis 330", (310, 330)), ("Rooms 220-200", (200, 220)), ("Open 0800-1700", None),
    ("Room 204", None),
])
def test_parse_room_range(text, rng):
    assert sl.parse_room_range(text) == rng


@pytest.mark.parametrize("text,arrow", [
    ("Sortie →", "right"), ("← Toilets", "left"), ("Exit ↑", "ahead"), ("Rooms 200-220 upstairs", "up"),
    ("Toilettes à gauche", "left"), ("Salles 300, à droite", "right"), ("Reception", None),
])
def test_detect_arrow(text, arrow):
    assert sl.detect_arrow(text) == arrow


@pytest.mark.parametrize("text,floor", [("2e étage", 2), ("Floor 3", 3), ("Level 1", 1), ("1st floor", 1),
                                        ("Niveau 0", 0), ("Room 204", None)])
def test_parse_floor_text(text, floor):
    assert sl.parse_floor_text(text) == floor


@pytest.mark.parametrize("text,lang", [("Sortie", "fr"), ("مخرج", "ar"), ("出口", "zh"), ("トイレ", "ja"),
                                       ("Exit", "en"), ("Salida", "es")])
def test_guess_script_lang(text, lang):
    assert sl.guess_script_lang(text) == lang


@pytest.mark.parametrize("text,target,meaning", [
    ("Sortie", "en", "exit"), ("Toilettes", "en", "toilets"), ("مخرج", "en", "exit"), ("出口", "en", "exit"),
    ("非常口", "en", "emergency exit"), ("Salles 200-220", "en", "rooms 200-220"), ("2e étage", "en", "floor 2"),
    ("Exit", "fr", "sortie"), ("Bonjour", "en", None),
])
def test_phrasebook(text, target, meaning):
    assert sl.phrasebook_translate(text, target) == meaning


def test_place_from_text():
    assert sl.place_from_text("Sortie") == "exit"
    assert sl.place_from_text("トイレ") == "toilet"
    assert sl.place_from_text("Escalier B") == "stairs"
    assert sl.place_from_text("Room 204") is None


def test_distance_estimate_monotonic():
    assert sl.estimate_distance_m(0.02) > sl.estimate_distance_m(0.05) > sl.estimate_distance_m(0.2)
    assert 0.5 <= sl.estimate_distance_m(0.9) and sl.estimate_distance_m(0.0001) <= 15


def test_extract_json_variants():
    assert sl.extract_json('{"a": 1}') == {"a": 1}
    assert sl.extract_json('Sure!\n```json\n{"a": {"b": [1, 2]}}\n```') == {"a": {"b": [1, 2]}}
    assert sl.extract_json('{"a": [1, 2,],}') == {"a": [1, 2]}
    assert sl.extract_json("no json here") is None
    assert sl.extract_json("") is None


def test_group_lines_joins_stacked_sign_but_not_doors():
    items = [{"text": "Salles 200-220", "box": (250, 60, 420, 88)},
             {"text": "2e étage", "box": (270, 92, 400, 118)},
             {"text": "204", "box": (520, 180, 556, 192)}]
    blocks = sl.group_lines(items)
    assert [b["text"] for b in blocks] == ["Salles 200-220 2e étage", "204"]


def test_observation_from_ocr():
    items = [{"text": "Salles 200-220", "box": (250, 60, 420, 88), "conf": 0.9},
             {"text": "2e étage", "box": (270, 92, 400, 118), "conf": 0.9},
             {"text": "204", "box": (520, 180, 556, 192), "conf": 0.9},
             {"text": "Escalier ←", "box": (20, 100, 150, 130), "conf": 0.8},
             {"text": "noise", "box": (0, 0, 10, 10), "conf": 0.1}]
    obs = sl.observation_from_ocr(items, 640, 480, "en")
    assert obs["doors"] == [{"label": "204", "side": "right", "approx_m": obs["doors"][0]["approx_m"]}]
    sign = next(s for s in obs["signs"] if s.get("rooms"))
    assert sign["rooms"] == [200, 220] and sign["floor"] == 2 and sign["lang"] == "fr"
    assert sign["meaning"] == "rooms 200-220 floor 2"
    assert obs["stairs"]["seen"] and obs["stairs"]["side"] == "left"
    assert all(s["text"] != "noise" for s in obs["signs"])


def test_merge_vlm_adds_meaning_doors_stairs_answer():
    obs = sl.observation_from_ocr([{"text": "Sortie", "box": (300, 50, 400, 80), "conf": 0.9}], 640, 480, "en")
    vlm = {"signs": [{"text": "Sortie", "lang": "fr", "meaning": "Way out", "arrow": "right"},
                     {"text": "Accueil", "meaning": "Reception", "side": "on the left"}],
           "doors": [{"label": "204", "side": "right", "approx_m": "3"}, {"label": "a door", "side": "left"}],
           "stairs": {"seen": True, "side": "left", "approx_m": 6, "direction": "up"},
           "landmarks": ["vending machine"], "answer": "A corridor with doors on the right."}
    out = sl.merge_vlm(obs, vlm)
    assert out["source"] == "ocr+vlm"
    sortie = next(s for s in out["signs"] if s["text"] == "Sortie")
    assert sortie["meaning"] == "Way out" and sortie["arrow"] == "right"
    acc = next(s for s in out["signs"] if s["text"] == "Accueil")
    assert acc["side"] == "left" and acc["place"] == "reception"
    assert out["doors"] == [{"label": "204", "side": "right", "approx_m": 3.0}]
    assert out["stairs"]["direction"] == "up" and out["answer"].startswith("A corridor")
    assert sl.merge_vlm(obs, None) == obs
    assert sl.merge_vlm(obs, {"signs": "garbage", "doors": [1, None]})["doors"] == []


def test_sign_sentences():
    fr = {"text": "Sortie →", "lang": "fr", "meaning": "exit", "arrow": "right", "side": "centre"}
    assert sl.sign_sentence(fr, "en") == "The sign says Sortie, exit, to the right."
    en = {"text": "Rooms 200-220", "lang": "en", "meaning": None, "arrow": None, "side": "left"}
    assert sl.sign_sentence(en, "en") == "Sign: Rooms 200 to 220, on your left."
    ar = {"text": "مخرج", "lang": "ar", "meaning": "exit", "arrow": None, "side": "centre"}
    assert sl.sign_sentence(ar, "en") == "Sign in Arabic: exit, ahead."
    assert sl.sign_sentence(ar, "fr") == "Panneau en arabe : exit, devant vous."


def test_vlm_prompt_mentions_language_and_safety():
    p = sl.build_vlm_prompt("fr", ["Sortie"], "Is anyone at the desk?")
    assert "French" in p and "Sortie" in p and "safe to cross" in p and "Is anyone at the desk?" in p


def test_fake_ocr_demo_walk():
    loop = sl.SlowLoop(demo=True)
    seen_doors, seen_signs = [], []
    for _ in range(len(sl.FakeOCR.SCRIPT)):
        o = loop.observe(b"", "en")
        seen_doors += [d["label"] for d in o["doors"]]
        seen_signs += [s["text"] for s in o["signs"]]
    assert seen_doors[:4] == ["201", "202", "203", "204"]
    assert any("Salles" in s for s in seen_signs) and any("Sortie" in s for s in seen_signs)


# ---------------------------------------------------------------- navigator
from server import config as cfg  # noqa: E402
from server import navigator as nv  # noqa: E402


@pytest.mark.parametrize("label,floor", [("204", 2), ("1204", 12), ("2.04", 2), ("B204", 2), ("12", None),
                                         ("012", None), (None, None), ("LT1", None)])
def test_floor_of_room(label, floor):
    assert nv.floor_of_room(label) == floor


def test_same_room_and_number():
    assert nv.same_room("204", "204") and nv.same_room("b-12", "B12") and not nv.same_room("204", "205")
    assert nv.room_number("2.04") == 204 and nv.room_number("none") is None


@pytest.mark.parametrize("nums,trend", [([201, 202, 203], 1), ([210, 208, 206], -1), ([201, 201], 0),
                                        ([201], 0), ([201, 203, 202, 204], 1)])
def test_number_trend(nums, trend):
    assert nv.number_trend(nums) == trend


def test_parity_side():
    assert nv.parity_side([(202, "right"), (201, "left"), (204, "right")], 206) == "right"
    assert nv.parity_side([(202, "right")], 206) is None


def _obs(doors=(), signs=(), stairs=None, lift=None):
    return {"doors": list(doors), "signs": list(signs), "stairs": stairs or {"seen": False},
            "lift": lift or {"seen": False}}


def test_nav_start_builds_goal_chain():
    n = nv.Navigator(current_floor=1)
    out = n.start({"intent": "go_to", "room": "204"}, 0.0)
    assert n.state()["goal"] == ["floor:2", "room:204"] and n.state()["subgoal_index"] == 0
    assert "room 204" in out[0]["say"] and "floor 2" in out[0]["say"]
    n2 = nv.Navigator(current_floor=2)
    n2.start({"intent": "go_to", "room": "204"}, 0.0)
    assert n2.state()["subgoal_index"] == 1


def test_nav_full_demo_walk_arrives_and_logs_landmarks():
    from server.slow_loop import SlowLoop
    n = nv.Navigator(current_floor=1)
    n.start({"intent": "go_to", "room": "204"}, 0.0)
    loop = SlowLoop(demo=True)
    said, landmarks, now = [], [], 0.0
    for _ in range(20):
        now += 2.5
        for o in n.update(loop.observe(b"", "en"), now) + n.tick(now):
            said.append(o["say"])
            if o.get("landmark"):
                landmarks.append(o["landmark"]["kind"])
        if n.arrived:
            break
    assert n.arrived and not n.active
    assert said[-1] == "You're at room 204. The door is on your right."
    assert any("Stairs on your left" in s and "Go up" in s for s in said)
    assert any("next door on your right" in s for s in said)
    assert landmarks[:2] == ["sign", "stairs"] and landmarks[-1] == "door"
    assert n.current_floor == 2


def test_nav_target_door_far_then_arrive():
    n = nv.Navigator(current_floor=2)
    n.start({"intent": "go_to", "room": "204"}, 0.0)
    out = n.update(_obs(doors=[{"label": "204", "side": "right", "approx_m": 5}]), 1.0)
    assert out[0]["say"] == "Room 204 is the next door on your right, about 5 metres."
    out = n.update(_obs(doors=[{"label": "204", "side": "right", "approx_m": 1.0}]), 2.0)
    assert out[0]["say"].startswith("You're at room 204") and out[0]["vibrate"]
    assert n.arrived


def test_nav_wrong_way_asks_to_turn_around():
    n = nv.Navigator(current_floor=2)
    n.start({"intent": "go_to", "room": "204"}, 0.0)
    n.update(_obs(doors=[{"label": "206", "side": "right", "approx_m": 3}]), 1.0)
    out = n.update(_obs(doors=[{"label": "208", "side": "right", "approx_m": 3}]), 3.0)
    assert "turn around" in out[0]["say"]


def test_nav_right_way_keeps_going():
    n = nv.Navigator(current_floor=2)
    n.start({"intent": "go_to", "room": "210"}, 0.0)
    n.update(_obs(doors=[{"label": "202", "side": "right", "approx_m": 3}]), 1.0)
    out = n.update(_obs(doors=[{"label": "204", "side": "right", "approx_m": 3}]), 3.0)
    assert out[0]["say"].startswith("Room 204 on your right. Keep going straight.")
    assert "should be on your right" in out[0]["say"]


def test_nav_single_number_makes_no_direction_claim():
    n = nv.Navigator(current_floor=2)
    n.start({"intent": "go_to", "room": "210"}, 0.0)
    out = n.update(_obs(doors=[{"label": "202", "side": "left", "approx_m": 3}]), 1.0)
    assert out[0]["say"] == "Room 202 on your left."


def test_nav_wrong_floor_detected_from_door_numbers():
    n = nv.Navigator(current_floor=None)
    n.start({"intent": "go_to", "room": "204"}, 0.0)
    n.update(_obs(doors=[{"label": "105", "side": "right", "approx_m": 3}]), 1.0)
    out = n.update(_obs(doors=[{"label": "107", "side": "right", "approx_m": 3}]), 3.0)
    assert n.current_floor == 1
    assert "floor 1 rooms" in out[0]["say"] and "stairs or a lift" in out[0]["say"]


def test_nav_sign_with_range_is_followed():
    n = nv.Navigator(current_floor=2)
    n.start({"intent": "go_to", "room": "215"}, 0.0)
    sign = {"text": "Rooms 210-220 →", "lang": "en", "meaning": None, "arrow": "right", "side": "centre",
            "rooms": [210, 220]}
    out = n.update(_obs(signs=[sign]), 1.0)
    assert out[0]["say"] == "Sign: Rooms 210 to 220, to the right." and out[0]["landmark"]["kind"] == "sign"
    assert n.update(_obs(signs=[sign]), 2.0) == []       # not repeated straight away


def test_nav_lift_for_floor_change():
    n = nv.Navigator(current_floor=0)
    n.start({"intent": "go_to", "room": "305"}, 0.0)
    out = n.update(_obs(lift={"seen": True, "side": "right", "approx_m": 4}), 1.0)
    assert "Lift on your right" in out[0]["say"] and "floor 3" in out[0]["say"]


def test_nav_place_goal_toilets():
    n = nv.Navigator()
    n.start({"intent": "go_to", "place": "toilet"}, 0.0)
    far = {"text": "Toilettes ←", "lang": "fr", "meaning": "toilets", "arrow": "left", "side": "centre",
           "place": "toilet"}
    out = n.update(_obs(signs=[far]), 1.0)
    assert out[0]["say"] == "The sign says Toilettes, toilets, to the left."
    door = {"text": "Toilettes", "lang": "fr", "meaning": "toilets", "arrow": None, "side": "left",
            "place": "toilet", "approx_m": 2}
    out = n.update(_obs(signs=[door]), 5.0)
    assert n.arrived and out[0]["say"] == "Toilets: on your left, about 2 metres."


def test_silence_guard_never_more_than_5s():
    n = nv.Navigator(current_floor=2)
    n.start({"intent": "go_to", "room": "204"}, 0.0)
    times, now = [0.0], 0.0
    while now < 60:
        now += 0.5
        n.update(_obs(), now)
        if n.tick(now):
            times.append(now)
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert max(gaps) <= cfg.SILENCE_MAX_S + 0.5


def test_silence_guard_quiet_when_not_navigating():
    n = nv.Navigator()
    assert n.tick(100.0) == []


def test_unsure_asks_to_stop_and_turn_never_guesses():
    n = nv.Navigator(current_floor=2)
    n.start({"intent": "go_to", "room": "204"}, 0.0)
    said, now = [], 0.0
    while now < 40:
        now += 0.5
        said += [o["say"] for o in n.update(_obs(), now) + n.tick(now)]
    assert any("Please stop, and turn slowly" in s for s in said)
    for s in said:   # no direction ever given without evidence
        assert "left" not in s and "right" not in s and "straight" not in s
    assert n.wants_llm()


def test_note_spoken_resets_guard():
    n = nv.Navigator(current_floor=2)
    n.start({"intent": "go_to", "room": "204"}, 0.0)
    n.note_spoken(4.0)
    assert n.tick(5.5) == []
    assert n.tick(9.5) != []


def test_llm_choice_is_constrained():
    assert nv.parse_llm_choice({"action": "turn_around"}) == "turn_around"
    assert nv.parse_llm_choice({"action": "jump left"}) == "stop_and_scan"
    assert nv.parse_llm_choice(None) == "stop_and_scan"
    n = nv.Navigator(current_floor=2)
    n.start({"intent": "go_to", "room": "204"}, 0.0)
    assert "turn slowly" in n.apply_llm_choice({"action": "nonsense"}, 1.0)[0]["say"]
    assert "Goal" in n.llm_prompt() and "stop_and_scan" in n.llm_prompt()


def test_stop_and_resume():
    n = nv.Navigator(current_floor=2)
    n.start({"intent": "go_to", "room": "204"}, 0.0)
    n.stop()
    assert n.update(_obs(doors=[{"label": "204", "side": "right", "approx_m": 1}]), 1.0) == []
    assert n.resume(2.0)
    assert n.active


def test_nav_french():
    n = nv.Navigator(lang="fr", current_floor=2)
    out = n.start({"intent": "go_to", "room": "204"}, 0.0)
    assert out[0]["say"].startswith("D'accord, direction salle 204")
    out = n.update(_obs(doors=[{"label": "204", "side": "left", "approx_m": 4}]), 1.0)
    assert out[0]["say"] == "La salle 204 est la prochaine porte à votre gauche, à environ 4 mètres."


# ---------------------------------------------------------------- landmarks + return trip
from server import landmarks as lmk  # noqa: E402


@pytest.mark.parametrize("a,b,d", [(0, 90, 90), (90, 0, -90), (350, 10, 20), (10, 350, -20), (0, 180, 180),
                                   (0, 0, 0)])
def test_heading_delta(a, b, d):
    assert lmk.heading_delta(a, b) == pytest.approx(d)


def test_cosine():
    assert lmk.cosine([1, 0], [1, 0]) == pytest.approx(1)
    assert lmk.cosine([1, 0], [0, 1]) == pytest.approx(0)
    assert lmk.cosine(None, [1]) == 0 and lmk.cosine([1, 2], [1]) == 0 and lmk.cosine([0, 0], [1, 1]) == 0


def test_turn_detector():
    td = lmk.TurnDetector(min_turn=60, settle_s=1.5)
    assert td.update(90, 0.0) is None
    assert td.update(100, 1.0) is None            # small wobble
    assert td.update(180, 2.0) is None            # turning...
    assert td.update(182, 3.0) is None
    assert td.update(181, 3.6) == "right"         # settled for 1.5 s
    assert td.update(180, 4.0) is None            # new reference
    td.update(95, 5.0)
    assert td.update(92, 7.0) == "left"
    assert td.update(None, 8.0) is None


def test_turn_detector_wraps_north():
    td = lmk.TurnDetector()
    td.update(350, 0.0)
    td.update(80, 1.0)
    assert td.update(80, 3.0) == "right"


def _demo_log():
    log = lmk.LandmarkLog()
    log.start(steps=0, heading=90, embedding=[1.0, 0.0, 0.0])
    log.add("sign", "Salles 200-220", side="centre", heading=90, steps=10, embedding=[0, 1, 0], arrow="ahead", now=1)
    log.add("stairs", "stairs up", side="left", heading=90, steps=24, direction="up", now=20)
    log.add("turn", "turn right", heading=180, steps=40, turn="right", now=40)
    log.add("door", "room 204", side="right", heading=180, steps=52, now=60)
    return log


def test_log_steps_since_prev_and_public_format():
    log = _demo_log()
    pub = log.public()
    assert [e["steps_since_prev"] for e in pub] == [10, 14, 16, 12]
    assert pub[1] == {"id": 2, "t": 20, "kind": "stairs", "label": "stairs up", "side": "left", "heading_deg": 90,
                      "steps_since_prev": 14, "embedding": None, "direction": "up"}
    assert all(not k.startswith("_") for e in pub for k in e)
    assert pub[2]["turn"] == "right"


def test_log_dedupes_repeats():
    log = lmk.LandmarkLog()
    log.start(0, 0)
    assert log.add("sign", "Exit", now=0.0)
    assert log.add("sign", "exit", now=5.0, embedding=[1.0]) is None
    assert log.entries[0]["embedding"] == [1.0]
    assert log.add("sign", "Exit", now=20.0)


def test_reverse_route_swaps_and_shifts_steps():
    plan = lmk.reverse_route(_demo_log().entries, start_embedding=[1.0, 0.0, 0.0])
    assert [p["kind"] for p in plan] == ["turn", "stairs", "sign", "start"]
    assert plan[0]["turn"] == "left"
    assert plan[1]["direction"] == "down" and plan[1]["side"] == "right"
    assert [p["steps_expected"] for p in plan] == [12, 16, 14, 10]
    assert plan[0]["heading_deg"] == 0
    assert plan[-1]["embedding"] == [1.0, 0.0, 0.0]


def test_reverse_route_not_at_last_landmark():
    log = _demo_log()
    plan = lmk.reverse_route(log.entries, at_last=False, steps_now=60)
    assert plan[0]["kind"] == "door" and plan[0]["side"] == "left" and plan[0]["steps_expected"] == 8
    assert lmk.reverse_route([]) == []


def test_describe_targets():
    assert lmk.describe_target({"kind": "stairs", "side": "right", "direction": "down"}) == \
        "stairs on your right, going down"
    assert lmk.describe_target({"kind": "turn", "turn": "left"}) == "turn left"
    assert lmk.describe_target({"kind": "door", "label": "room 204", "side": "left"}) == "room 204 on your left"
    assert lmk.describe_target({"kind": "start", "label": "start"}) == "the start"
    assert lmk.describe_target({"kind": "turn", "turn": "right"}, "fr") == "tournez à droite"


def test_matches_observation():
    obs = {"signs": [{"text": "Salles 200-220 2e étage"}], "doors": [{"label": "204"}], "stairs": {"seen": True}}
    assert lmk.matches_observation({"kind": "sign", "label": "Salles 200-220"}, obs)
    assert lmk.matches_observation({"kind": "door", "label": "room 204"}, obs)
    assert lmk.matches_observation({"kind": "stairs", "label": "stairs up"}, obs)
    assert not lmk.matches_observation({"kind": "sign", "label": "Sortie"}, obs)
    assert not lmk.matches_observation({"kind": "lift", "label": "lift"}, obs)


def test_return_trip_full():
    trip = lmk.ReturnTrip(lmk.reverse_route(_demo_log().entries))
    first = trip.start(0.0, steps=52)[0]
    assert "3 landmarks" in first and "Next, in about 12 steps: turn left." in first
    assert trip.update(None, None, 60, 1.0) == []                       # walking, no turn yet
    assert "Turn left. Confirmed." in trip.update(None, None, 64, 2.0, turn="left")[0]
    out = trip.update({"stairs": {"seen": True}, "signs": [], "doors": []}, None, 80, 3.0)
    assert out[0].startswith("Stairs on your right, going down. Confirmed.")
    out = trip.update({"signs": [{"text": "Salles 200-220"}], "doors": [], "stairs": {}}, None, 94, 4.0)
    assert "Next, in about 10 steps: the start." in out[0]
    assert trip.update(None, None, 100, 5.0) == []
    assert trip.update(None, None, 104, 6.0) == ["You're back at the start."]
    assert trip.done and not trip.active


def test_return_trip_embedding_match_and_not_found():
    log = lmk.LandmarkLog()
    log.start(0, 0)
    log.add("stairs", "stairs up", steps=10, embedding=[0, 1, 0], direction="up", now=0)
    log.add("door", "room 204", steps=20, now=10)
    trip = lmk.ReturnTrip(lmk.reverse_route(log.entries))
    trip.start(0.0, steps=20)
    # Wrong picture, far past the expected distance: ask to stop and turn.
    out = trip.update({"signs": [], "doors": [], "stairs": {}}, [1, 0, 0], 50, 1.0)
    assert out and "haven't found the stairs" in out[0]
    # Matching picture confirms the stairs.
    out = trip.update({"signs": [], "doors": [], "stairs": {}}, [0, 1, 0], 51, 2.0)
    assert "Confirmed" in out[0]


def test_return_trip_passes_invisible_sign_by_steps_and_skip():
    log = lmk.LandmarkLog()
    log.start(0, 0)
    log.add("sign", "Exit", steps=10, now=0)
    log.add("sign", "Toilets", steps=20, now=10)
    log.add("door", "room 9", steps=30, now=20)
    trip = lmk.ReturnTrip(lmk.reverse_route(log.entries))
    trip.start(0.0, steps=30)
    out = trip.update({"signs": [], "doors": [], "stairs": {}}, None, 46, 1.0)   # 16 >= 1.2*10+4
    assert out[0].startswith("We should have passed the sign Toilets.")
    out = trip.skip(2.0, steps=47)
    assert "the start" in out[0]


def test_return_trip_no_way_to_confirm_start_is_honest():
    log = lmk.LandmarkLog()
    log.start(None, None)
    log.add("stairs", "stairs up", now=0, direction="up")
    log.add("door", "room 204", now=10)
    trip = lmk.ReturnTrip(lmk.reverse_route(log.entries))
    trip.start(0.0)
    out = trip.update({"stairs": {"seen": True}, "signs": [], "doors": []}, None, None, 1.0)
    assert "last landmark" in out[0] and trip.done


def test_return_trip_silence_guard():
    trip = lmk.ReturnTrip(lmk.reverse_route(_demo_log().entries))
    trip.start(0.0, 52)
    assert trip.tick(3.0) == []
    assert trip.tick(5.5) == ["Next: turn left."]


def test_tiny_embedder_similarity():
    import io as _io
    from PIL import Image, ImageDraw

    def jpg(color, box):
        im = Image.new("RGB", (640, 480), color)
        ImageDraw.Draw(im).rectangle(box, fill=(255, 255, 255))
        b = _io.BytesIO()
        im.save(b, "JPEG")
        return b.getvalue()
    e = lmk.TinyEmbedder()
    a, a2, b = e(jpg((40, 80, 160), (100, 100, 300, 300))), e(jpg((42, 82, 158), (105, 100, 305, 300))), \
        e(jpg((180, 60, 30), (400, 50, 600, 450)))
    assert len(a) == lmk.TinyEmbedder.dim
    assert lmk.cosine(a, a2) > 0.9 > lmk.cosine(a, b)


def test_save_route_writes_no_frames(tmp_path):
    p = lmk.save_route(_demo_log(), tmp_path)
    data = p.read_text()
    assert "Salles 200-220" in data and "_steps_abs" not in data and "jpeg" not in data.lower()


def test_skip_intent():
    assert voice.parse_intent("skip")["intent"] == "skip"
    assert voice.parse_intent("found it")["intent"] == "skip"


def test_phrasebook_ocr_misread_floor_does_not_garble():
    out = sl.phrasebook_translate("Salles 200-220 2Ze étage", "en")
    assert out == "rooms 200-220 2Ze floor"


def test_observation_is_json_safe_with_numpy_numbers():
    import json as _json
    items = [{"text": "204", "box": tuple(np.float64(v) for v in (520, 220, 600, 260)), "conf": np.float64(0.9)}]
    obs = sl.observation_from_ocr(items, 640, 480, "en")
    _json.dumps(obs)
    assert type(obs["doors"][0]["approx_m"]) is float


def test_policy_escalation_bypasses_cooldown():
    pol = alerts.AlertPolicy(cooldown_s=3.0)
    standing = {"kind": "person", "side": "centre", "urgency": 1, "key": "t1", "approaching": False}
    coming = {"kind": "person", "side": "centre", "urgency": 2, "key": "t1", "approaching": True}
    assert pol.filter([standing], 0.0) == [standing]
    assert pol.filter([standing], 1.0) == []             # same thing again: cooldown
    assert pol.filter([coming], 1.2) == [coming]          # it started approaching: say it now
    assert pol.filter([coming], 2.0) == []                # and then the cooldown applies again


def test_fast_down_and_guide_lost_are_translated():
    from server.i18n import t
    assert t("fast_down", "fr").startswith("Attention : la détection des obstacles ne fonctionne pas")
    assert t("guide_lost", "fr") == "Guide perdu, arrêtez-vous."
    assert t("guide_lost", "es") == "Guide lost, please stop."      # other languages fall back to English


def test_eval_report_uses_only_phone_measured_latency():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import eval_report
    rows = [{"event": "alert", "text": "Chair ahead", "t": 0.0, "extra": {"kind": "chair", "server_ms": -3000}},
            {"event": "latency", "text": "alert", "t": 1.0, "extra": {"latency_ms": 420}}]
    out = "\n".join(eval_report.summarise_events(rows))
    assert "median 420 ms" in out and "frame -> sound on phone" in out
    assert "-3000" not in out and "alert sent" not in out
