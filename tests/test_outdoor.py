"""Outdoor leg: map conversion, routing, guidance, GPS smoothing, place search (pure logic)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import download_area as da  # noqa: E402
import make_sample_map as sm  # noqa: E402
from server import outdoor as od  # noqa: E402
from server.voice import parse_choice, parse_intent, place_query  # noqa: E402


@pytest.fixture(scope="module")
def omap(tmp_path_factory):
    d = sm.build(tmp_path_factory.mktemp("maps"))
    return od.OutdoorMap.load(d)


def xy(x, y):
    return sm.ll(x, y)


# ---- converter (download_area.py) -----------------------------------------
def test_parse_bbox_and_slug():
    assert da.parse_bbox("6.51,3.38,6.52,3.40") == (6.51, 3.38, 6.52, 3.40)
    assert da.parse_bbox("University of Lagos, Akoka") is None
    with pytest.raises(ValueError):
        da.parse_bbox("6.52,3.38,6.51,3.40")
    assert da.slugify("Gare de Lyon, Paris") == "gare-de-lyon-paris"
    assert da.slugify("Université Paris-Saclay") == "universite-paris-saclay"
    assert 1.0 < da.bbox_area_km2(da.bbox_around(6.5, 3.4, 600)) < 1.6


def test_names_of_keeps_every_language():
    tags = {"name": "Main Library", "name:fr": "Bibliothèque", "name:zh-Hans": "图书馆", "alt_name": "Lib",
            "building": "yes", "ref": "L1", "amenity": "library"}
    n = da.names_of(tags)
    assert n == {"name": "Main Library", "name:fr": "Bibliothèque", "name:zh-Hans": "图书馆", "alt_name": "Lib",
                 "ref": "L1"}
    assert da.place_kind({"highway": "bus_stop", "name": "X"}) == "bus_stop"
    assert da.place_kind({"entrance": "main"}) == "entrance"
    assert da.place_kind({"natural": "tree"}) is None


def test_build_graph_from_overpass_elements():
    els = [{"type": "node", "id": 1, "lat": 0.0, "lon": 0.0},
           {"type": "node", "id": 2, "lat": 0.0, "lon": 0.001, "tags": {"highway": "crossing"}},
           {"type": "node", "id": 3, "lat": 0.001, "lon": 0.001},
           {"type": "way", "id": 10, "nodes": [1, 2], "tags": {"highway": "footway", "name": "A"}},
           {"type": "way", "id": 11, "nodes": [2, 3], "tags": {"highway": "steps"}},
           {"type": "way", "id": 12, "nodes": [3, 99], "tags": {"highway": "path"}}]   # 99 missing: skipped
    g = da.build_graph(els)
    assert len(g["nodes"]) == 3 and len(g["edges"]) == 2
    assert 105 < g["edges"][0][2] < 117 and g["names"][g["edges"][0][3]] == "A"
    assert g["edges"][1][4] == "steps"
    assert g["node_flags"] == {"1": "crossing"}


def test_entrances_attach_to_nearest_building(omap):
    eng = next(p for p in omap.places if p["names"].get("name") == "Faculty of Engineering")
    lib = next(p for p in omap.places if p["names"].get("name") == "Main Library")
    assert eng["entrances"][0]["type"] == "main" and lib["entrances"]
    annex = next(p for p in omap.places if p["names"].get("name") == "Engineering Annex")
    assert "entrances" not in annex
    assert all(p["names"] for p in omap.places)            # the unnamed bench is not a destination


def test_list_areas(tmp_path):
    sm.build(tmp_path)
    areas = da.list_areas(tmp_path)
    assert [a["slug"] for a in areas] == ["sample"] and areas[0]["fictional"]


# ---- geometry and words ------------------------------------------------------
def test_geometry():
    a, b = xy(0, 0), xy(100, 0)
    assert od.haversine(a, b) == pytest.approx(100, abs=0.5)
    assert od.bearing(a, b) == pytest.approx(90, abs=0.5)
    assert od.bearing(a, xy(0, 100)) == pytest.approx(0, abs=0.5)
    assert od.ang_diff(350, 10) == 20 and od.ang_diff(10, 350) == -20
    d, t = od.point_segment((5, 5), (0, 0), (10, 0))
    assert d == 5 and t == 0.5
    assert od.haversine(od.destination(a, 45, 50), a) == pytest.approx(50, abs=0.5)


def test_turn_and_clock_words():
    assert od.turn_type(5) == "straight" and od.turn_type(-40) == "slight_left"
    assert od.turn_type(90) == "right" and od.turn_type(-150) == "sharp_left" and od.turn_type(178) == "uturn"
    assert od.clock_words(0) == "straight ahead" and od.clock_words(60) == "2 o'clock"
    assert od.clock_words(-90) == "9 o'clock" and od.clock_words(180) == "behind you"
    assert od.clock_words(60, "fr") == "2 heures"
    assert od.cardinal(44) == "north-east" and od.cardinal(270, "fr") == "ouest"
    assert od.dist_words(23) == "25 metres" and od.dist_words(87) == "90 metres"
    assert od.dist_words(430) == "450 metres" and od.dist_words(1260) == "1.3 kilometres"
    assert od.dist_words(1260, "fr") == "1,3 kilomètres"
    assert od.turn_phrase("left", "Senate Lane") == "turn left onto Senate Lane"
    assert od.turn_phrase("right", "Senate Lane", "fr") == "tournez à droite sur Senate Lane"


# ---- routing -------------------------------------------------------------------
def test_shortest_route_and_maneuvers(omap):
    r = omap.route(xy(-200, 0), xy(250, 300))
    # Main Road east 200 m, Library Walk north 300 m, Senate Lane east 250 m
    assert r.length == pytest.approx(750, abs=3)
    turns = [(round(m.at), m.kind, m.street) for m in r.maneuvers if not m.hazard]
    assert turns == [(200, "left", "Library Walk"), (500, "right", "Senate Lane")]


def test_route_warns_about_steps_and_crossings(omap):
    r = omap.route(xy(150, 0), xy(205, -255))      # down Lagoon Path, with its steps
    kinds = [m.kind for m in r.maneuvers if m.hazard]
    assert "steps" in kinds
    r2 = omap.route(xy(-100, 0), xy(0, -100))      # across Main Road on the crossing footway
    assert any(m.kind == "crossing" for m in r2.maneuvers)


def test_route_same_edge_and_snap(omap):
    r = omap.route(xy(-100, 3), xy(-60, -2))
    assert r.length == pytest.approx(40, abs=1)
    assert omap.route(xy(5000, 5000), xy(0, 0)) is None


def test_route_projection(omap):
    r = omap.route(xy(-200, 0), xy(0, 300))
    d, along = r.project(xy(-100, 6))
    assert d == pytest.approx(6, abs=0.5) and along == pytest.approx(100, abs=1)
    p = r.point_at(250)
    assert od.haversine(p, xy(0, 50)) < 1


# ---- smoothing -------------------------------------------------------------------
def test_gps_smoother_averages_and_resets_on_jump():
    s = od.GpsSmoother()
    for i, dx in enumerate([4, -4, 4, -4, 0]):
        est = s.add(*xy(dx, 0), 5, t=i)
    assert od.haversine(est, xy(0, 0)) < 2.5
    assert len(s.fixes) == 5
    s.add(*xy(0, 0), 5, t=5)
    assert len(s.fixes) == 5                         # only the last 5
    far = s.add(*xy(500, 0), 5, t=6)
    assert od.haversine(far, xy(500, 0)) < 0.5       # a real jump restarts the average
    # an inaccurate fix counts less
    s2 = od.GpsSmoother()
    s2.add(*xy(0, 0), 4, t=0)
    e2 = s2.add(*xy(30, 0), 40, t=1)
    assert od.haversine(e2, xy(0, 0)) < 5


# ---- guide ------------------------------------------------------------------------
def _walk(guide, pts, t0=0.0, heading=None):
    outs, t = [], t0
    for p in pts:
        t += 1
        outs += guide.update(p[0], p[1], 5, t, heading) + guide.tick(t)
    return outs, t


def _line(a, b, step=4):
    import math
    n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
    return [xy(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]


def _place(omap, name):
    return next(p for p in omap.places if p["names"].get("name") == name)


def test_guide_turn_by_turn_and_arrival(omap):
    g = od.OutdoorGuide(omap, "en")
    g.update(*xy(-100, 0), 5, 0.0, heading=90)
    first = g.start(_place(omap, "Main Library"), 0.0)
    assert first[0]["text"].startswith("Okay, going to Main Library, 300 metres walk. Walk straight ahead along "
                                       "Main Road.")
    outs, t = _walk(g, _line((-100, 0), (0, 0)) + _line((0, 0), (0, 200)), heading=90)
    texts = [o["text"] for o in outs]
    assert any(x.startswith("In ") and "turn left onto Library Walk" in x for x in texts)
    assert "Turn left onto Library Walk now." in texts
    assert outs[-1]["event"] == "out_arrived" and outs[-1]["building"] is True
    assert g.arrived and not g.active
    assert not any("safe" in x.lower() for x in texts)


def test_guide_never_silent_more_than_5s(omap):
    g = od.OutdoorGuide(omap, "en")
    g.update(*xy(-300, 0), 5, 0.0)
    g.start(_place(omap, "Main Library"), 0.0)
    spoken = [0.0]
    t = 0.0
    for p in _line((-300, 0), (-200, 0), step=0.6):      # slow walk along a straight road
        t += 0.5
        for o in g.update(p[0], p[1], 5, t) + g.tick(t):
            spoken.append(t)
    gaps = [b - a for a, b in zip(spoken, spoken[1:])]
    assert max(gaps) <= 5.0
    assert any("Keep going straight" in o["text"] for o in g.tick(t + 6))


def test_guide_off_route_reroutes(omap):
    g = od.OutdoorGuide(omap, "en")
    g.update(*xy(-100, 0), 5, 0.0)
    g.start(_place(omap, "Main Library"), 0.0)
    outs, t = _walk(g, _line((-100, 0), (0, 0)) + _line((0, 0), (60, 0)))   # missed the left turn
    ev = [o["event"] for o in outs]
    assert "out_reroute" in ev
    assert g.reroutes == 1
    re_text = next(o["text"] for o in outs if o["event"] == "out_reroute")
    assert re_text.startswith("You're off the route. Finding a new way.")
    # one bad fix alone does not re-route
    g2 = od.OutdoorGuide(omap, "en")
    g2.update(*xy(-100, 0), 5, 0.0)
    g2.start(_place(omap, "Main Library"), 0.0)
    g2.update(*xy(-90, 0), 5, 1.0)
    assert g2.update(*xy(-90, 35), 5, 2.0) == []


def test_guide_crossing_warning_never_says_safe(omap):
    g = od.OutdoorGuide(omap, "fr")
    g.update(*xy(-100, 0), 5, 0.0)
    g.start(_place(omap, "Lagoon Café"), 0.0)
    outs, _ = _walk(g, _line((-100, 0), (0, 0)) + _line((0, 0), (0, -250)))
    texts = " ".join(o["text"] for o in outs)
    assert "Passage pour piétons" in texts
    assert "sûr" not in texts and "safe" not in texts


def test_guide_facing_away_and_cardinal_start(omap):
    g = od.OutdoorGuide(omap, "en")
    g.update(*xy(-100, 0), 5, 0.0)          # no compass yet
    first = g.start(_place(omap, "Main Library"), 0.0)[0]["text"]
    assert "Head east along Main Road" in first
    g.set_heading(270)                       # facing west, route goes east
    out = []
    for t in (1, 2, 3, 4, 5):
        out += g.tick(t)
    assert any(o["event"] == "out_facing_away" for o in out)


def test_guide_weak_gps(omap):
    g = od.OutdoorGuide(omap, "en")
    g.update(*xy(-100, 0), 5, 0.0)
    g.start(_place(omap, "Main Library"), 0.0)
    out = g.update(*xy(-95, 0), 80, 1.0)
    assert out and out[0]["event"] == "out_weak_gps"


def test_where_am_i(omap):
    g = od.OutdoorGuide(omap, "en")
    g.update(*xy(-150, 4), 5, 0.0, heading=0)
    w = g.where()
    assert w.startswith("You're on Main Road.") and "Campus Bookshop is" in w and "metres" in w
    g2 = od.OutdoorGuide(omap, "en")
    assert g2.where().startswith("I'm waiting for GPS")


# ---- place search -------------------------------------------------------------------
def test_normalize_and_name_score():
    assert od.normalize("Faculté d'Ingénierie") == "faculte ingenierie"
    assert od.name_score("library", "Main Library") >= 0.75
    assert od.name_score("libary", "Main Library") >= 0.7          # typo
    assert od.name_score("main library", "Main Library") == 1.0
    assert od.name_score("bookshop", "Senate Building") < 0.6


def test_search_places_multilingual(omap):
    def top(q):
        res = od.search_places(q, omap.places)
        return od.display_name(res[0][1]) if res else None
    assert top("Main Library") == "Main Library"
    assert top("la bibliothèque principale") == "Main Library"
    assert top("المكتبة الرئيسية") == "Main Library"
    assert top("كلية الهندسة") == "Faculty of Engineering"
    assert top("FE") == "Faculty of Engineering"                  # ref
    assert top("lagoon cafe") == "Lagoon Café"                      # accents optional
    assert top("bus stop") == "Campus Gate Bus Stop"
    assert top("pizza hut") is None
    assert od.display_name(_place(omap, "Main Library"), "fr") == "Bibliothèque principale"


def test_choose_or_ask(omap):
    how, places = od.choose_or_ask(od.search_places("engineering", omap.places))
    assert how == "ask" and {od.display_name(p) for p in places} == {"Faculty of Engineering", "Engineering Annex"}
    how, places = od.choose_or_ask(od.search_places("faculty of engineering", omap.places))
    assert how == "one" and od.display_name(places[0]) == "Faculty of Engineering"
    assert od.choose_or_ask([]) == ("none", [])
    g = od.OutdoorGuide(omap, "en")
    g.update(*xy(-100, 0), 5, 0.0)
    text = g.describe_choices(places + [_place(omap, "Engineering Annex")])
    assert text.startswith("I found 2 places. 1: Faculty of Engineering,") and "Say one, two or three." in text


def test_target_is_main_entrance(omap):
    eng = _place(omap, "Faculty of Engineering")
    assert od.haversine(od.target_point(eng), xy(250, 330)) < 1


# ---- map store / demo walker -----------------------------------------------------
def test_map_store_picks_area(tmp_path):
    sm.build(tmp_path)
    assert od.MapStore(tmp_path).areas() == []                     # sample hidden outside demo mode
    store = od.MapStore(tmp_path, include_sample=True)
    assert store.names() == ["Wayfarer Sample Campus (fictional)"]
    assert store.for_position(xy(0, 0)) is not None
    assert store.for_position((48.85, 2.35)) is None
    assert store.for_position(None) is not None                    # the only map


def test_demo_walker_reaches_destination(omap):
    g = od.OutdoorGuide(omap, "en")
    w = od.DemoWalker(omap.meta["demo_start"], speed=4.0)
    lat, lon, acc, hd = w.step(0, g)
    g.update(lat, lon, acc, 0.0, hd)
    g.start(_place(omap, "Faculty of Engineering"), 0.0)
    t = 0.0
    while g.active and t < 600:
        t += 1
        lat, lon, acc, hd = w.step(1.0, g)
        g.update(lat, lon, acc, t, hd)
        g.tick(t)
    assert g.arrived and g.reroutes >= 1


# ---- voice ---------------------------------------------------------------------------
def test_outdoor_intents():
    assert parse_intent("take me to the library") == {"intent": "go_to", "query": "library"}
    assert parse_intent("Emmène-moi à la Bibliothèque principale")["query"] == "bibliothèque principale"
    r = parse_intent("take me to room 204 in the Faculty of Engineering")
    assert r["room"] == "204" and r["query"] == "faculty of engineering"
    assert "query" not in parse_intent("take me to room 204 on floor 2")
    assert parse_intent("take me to the exit") == {"intent": "go_to", "place": "exit"}
    assert parse_intent("list maps") == {"intent": "list_maps"}
    assert parse_intent("where is my bag?")["question"] == "where is my bag?"
    assert place_query("go to كلية الهندسة") == "كلية الهندسة"
    assert place_query("take me there") is None
    assert [parse_choice(x) for x in ("one", "the second one", "number 3", "troisième", "banana")] == [1, 2, 3, 3,
                                                                                                    None]
