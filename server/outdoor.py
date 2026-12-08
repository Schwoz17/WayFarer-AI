"""Outdoor leg: offline walking routes on a downloaded OpenStreetMap area.

Everything here is pure logic over the files that scripts/download_area.py wrote
(maps/<area>/graph.json, places.json, meta.json): no internet, no models.

    route      shortest walking path (A*) between two GPS points on the local graph
    guide      turn-by-turn instructions ("In 20 metres, turn left onto Senate Lane."),
               crossing / steps warnings, off-route detection (> 25 m) and re-routing,
               arrival within 15 m, a 5 s silence guard, "Where am I?"
    smoother   weighted average of the last 5 GPS fixes
    search     "take me to <place>": fuzzy match over every OSM name variant
               (name, name:en, name:fr, name:ar, alt_name, ref ...), top 3 if unclear

Run `python -m server.outdoor` for a simulated walk on the bundled sample map.
"""
from __future__ import annotations

import heapq
import json
import math
import random
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

R_EARTH = 6371008.8
OFF_ROUTE_M = 25.0         # further than this from the route = off route
OFF_ROUTE_FIXES = 2        # ... for this many fixes in a row before re-routing
ARRIVE_M = 15.0            # within this of the destination = arrived
ANNOUNCE_FAR_M = 40.0      # "In 30 metres, turn left"
ANNOUNCE_NOW_M = 12.0      # "Turn left now"
HAZARD_WARN_M = 20.0       # crossings and steps
SILENCE_MAX_S = 5.0
FACING_COOLDOWN_S = 8.0
FACING_AFTER_S = 3.0        # mismatch must last this long
WEAK_GPS_M = 40.0          # accuracy worse than this: say so
STALE_FIX_S = 10.0


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------
def haversine(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(min(1.0, h)))


def bearing(a, b) -> float:
    """Initial compass bearing from a to b, degrees 0..360 (0 = north, 90 = east)."""
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlon = math.radians(b[1] - a[1])
    x = math.sin(dlon) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return math.degrees(math.atan2(x, y)) % 360


def ang_diff(a: float, b: float) -> float:
    """Signed smallest angle from a to b, -180..180 (positive = clockwise = right)."""
    return (b - a + 180.0) % 360.0 - 180.0


def destination(p, brg: float, dist_m: float):
    """Point dist_m from p along compass bearing brg (flat-earth, fine for < a few km)."""
    dy = dist_m * math.cos(math.radians(brg))
    dx = dist_m * math.sin(math.radians(brg))
    return (p[0] + dy / 111320.0, p[1] + dx / (111320.0 * max(0.01, math.cos(math.radians(p[0])))))


class Proj:
    """Local flat projection (metres east, north) around a reference point."""

    def __init__(self, lat0: float, lon0: float):
        self.lat0, self.lon0 = lat0, lon0
        self.kx = 111320.0 * math.cos(math.radians(lat0))
        self.ky = 111320.0

    def xy(self, p):
        return ((p[1] - self.lon0) * self.kx, (p[0] - self.lat0) * self.ky)

    def ll(self, x, y):
        return (self.lat0 + y / self.ky, self.lon0 + x / self.kx)


def point_segment(p, a, b):
    """Distance from p to segment ab (all xy) and the position t in [0, 1] along it."""
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    qx, qy = ax + t * dx, ay + t * dy
    return math.hypot(p[0] - qx, p[1] - qy), t


# --------------------------------------------------------------------------
# Spoken words
# --------------------------------------------------------------------------
OUT_PHRASES = {
    "en": {
        "no_maps": "There's no offline map for this area. Download one at home with the download area script.",
        "no_fix": "I'm waiting for GPS. Please stand still in the open for a moment.",
        "not_found": "I couldn't find {query} on the offline map.",
        "choices": "I found {n} places. {items}. Say one, two or three.",
        "choice_item": "{i}: {name}, {dist} {dir}",
        "choose_again": "Please say one, two or three, or say stop.",
        "no_route": "I can't find a walking path to {place} on the offline map.",
        "start": "Okay, going to {place}, {dist} walk. {first}",
        "first_clock": "Turn to your {clock} and walk along {street}.",
        "first_ahead": "Walk straight ahead along {street}.",
        "first_behind": "Turn around slowly and walk along {street}.",
        "first_cardinal": "Head {cardinal} along {street}.",
        "this_path": "this path",
        "in_dist": "In {dist}, {turn}.",
        "now": "{turn} now.",
        "crossing": "Road crossing in {dist}. Stop at the kerb and listen for traffic. I can't judge traffic for you.",
        "steps": "Steps in {dist}. Slow down and find the handrail.",
        "keep": "Keep going straight, {dist} to the next turn.",
        "keep_dest": "Keep going, {dist} to {place}.",
        "off_route": "You're off the route. Finding a new way.",
        "reroute_fail": "I can't find a path from here. Please stop and ask someone nearby.",
        "arrived": "You've arrived at {place}.",
        "arrived_dir": "You've arrived near {place}. It's {where}, about {dist}.",
        "facing_away": "The route is behind you. Please stop and turn around slowly.",
        "bear": "Turn towards your {clock}.",
        "weak_gps": "GPS is weak here. Please stop for a moment and I'll try again.",
        "where_street": "You're on {street}.",
        "where_unknown_street": "You're on an unnamed path.",
        "where_place": "{place} is {where}, about {dist}.",
        "where_none": "I can't place you on the offline map.",
        "maps": "Offline maps: {names}.",
        "maps_none": "No offline maps yet. Download one at home with the download area script.",
        "clock": "{h} o'clock",
        "ahead": "straight ahead",
        "behind": "behind you",
        "metres": "{n} metres",
        "km": "{n} kilometres",
        "turn_left": "turn left", "turn_right": "turn right",
        "turn_slight_left": "bear left", "turn_slight_right": "bear right",
        "turn_sharp_left": "turn sharp left", "turn_sharp_right": "turn sharp right",
        "turn_straight": "carry straight on", "turn_uturn": "turn around",
        "onto": "{turn} onto {street}",
        "cardinals": "north|north-east|east|south-east|south|south-west|west|north-west",
    },
    "fr": {
        "no_maps": "Il n'y a pas de carte hors ligne pour cette zone. Téléchargez-en une avec le script download area.",
        "no_fix": "J'attends le GPS. Restez immobile à découvert un instant.",
        "not_found": "Je n'ai pas trouvé {query} sur la carte hors ligne.",
        "choices": "J'ai trouvé {n} lieux. {items}. Dites un, deux ou trois.",
        "choice_item": "{i} : {name}, {dist} {dir}",
        "choose_again": "Dites un, deux ou trois, ou dites stop.",
        "no_route": "Je ne trouve pas de chemin à pied vers {place} sur la carte hors ligne.",
        "start": "D'accord, on va à {place}, {dist} à pied. {first}",
        "first_clock": "Tournez vers {clock} et marchez le long de {street}.",
        "first_ahead": "Marchez tout droit le long de {street}.",
        "first_behind": "Faites demi-tour lentement et marchez le long de {street}.",
        "first_cardinal": "Allez vers le {cardinal} le long de {street}.",
        "this_path": "ce chemin",
        "in_dist": "Dans {dist}, {turn}.",
        "now": "Maintenant, {turn}.",
        "crossing": "Passage pour piétons dans {dist}. Arrêtez-vous au bord du trottoir et écoutez la circulation. Je ne peux pas juger la circulation pour vous.",
        "steps": "Des marches dans {dist}. Ralentissez et cherchez la rampe.",
        "keep": "Continuez tout droit, {dist} jusqu'au prochain virage.",
        "keep_dest": "Continuez, {dist} jusqu'à {place}.",
        "off_route": "Vous avez quitté l'itinéraire. Je cherche un autre chemin.",
        "reroute_fail": "Je ne trouve pas de chemin d'ici. Arrêtez-vous et demandez à quelqu'un.",
        "arrived": "Vous êtes arrivé à {place}.",
        "arrived_dir": "Vous êtes près de {place}. C'est {where}, à environ {dist}.",
        "facing_away": "L'itinéraire est derrière vous. Arrêtez-vous et tournez-vous lentement.",
        "bear": "Tournez vers {clock}.",
        "weak_gps": "Le GPS est faible ici. Arrêtez-vous un instant.",
        "where_street": "Vous êtes sur {street}.",
        "where_unknown_street": "Vous êtes sur un chemin sans nom.",
        "where_place": "{place} est {where}, à environ {dist}.",
        "where_none": "Je ne vous trouve pas sur la carte hors ligne.",
        "maps": "Cartes hors ligne : {names}.",
        "maps_none": "Pas encore de carte hors ligne. Téléchargez-en une avec le script download area.",
        "clock": "{h} heures",
        "ahead": "droit devant",
        "behind": "derrière vous",
        "metres": "{n} mètres",
        "km": "{n} kilomètres",
        "turn_left": "tournez à gauche", "turn_right": "tournez à droite",
        "turn_slight_left": "prenez légèrement à gauche", "turn_slight_right": "prenez légèrement à droite",
        "turn_sharp_left": "tournez franchement à gauche", "turn_sharp_right": "tournez franchement à droite",
        "turn_straight": "continuez tout droit", "turn_uturn": "faites demi-tour",
        "onto": "{turn} sur {street}",
        "cardinals": "nord|nord-est|est|sud-est|sud|sud-ouest|ouest|nord-ouest",
    },
}


def lang2(lang: str | None) -> str:
    code = (lang or "en").split("-")[0].lower()
    return code if code in OUT_PHRASES else "en"


def say(key: str, lang: str = "en", **kw) -> str:
    table = OUT_PHRASES[lang2(lang)]
    text = table.get(key) or OUT_PHRASES["en"][key]
    return text.format(**kw)


def round_distance(m: float) -> float:
    """Distances people can use: 5 m steps under 30 m, 10 m under 100, 50 m under 1 km."""
    if m < 30:
        return max(5, int(round(m / 5.0)) * 5)
    if m < 100:
        return int(round(m / 10.0)) * 10
    if m < 1000:
        return int(round(m / 50.0)) * 50
    return round(m / 1000.0, 1)


def dist_words(m: float, lang: str = "en") -> str:
    r = round_distance(m)
    if m >= 1000:
        n = f"{r:g}" if lang2(lang) == "en" else f"{r:g}".replace(".", ",")
        return say("km", lang, n=n)
    return say("metres", lang, n=int(r))


def clock_hour(rel_deg: float) -> int:
    """Relative bearing (0 = ahead, 90 = right) -> clock hour 1..12."""
    h = int(round((rel_deg % 360) / 30.0)) % 12
    return 12 if h == 0 else h


def clock_words(rel_deg: float, lang: str = "en") -> str:
    rel = ang_diff(0, rel_deg)
    if abs(rel) < 15:
        return say("ahead", lang)
    if abs(rel) > 165:
        return say("behind", lang)
    return say("clock", lang, h=clock_hour(rel))


def cardinal(brg: float, lang: str = "en") -> str:
    names = say("cardinals", lang).split("|")
    return names[int(round((brg % 360) / 45.0)) % 8]


def turn_type(delta: float) -> str:
    """Signed turn angle (positive = right) -> straight / slight_x / x / sharp_x / uturn."""
    a = abs(delta)
    side = "right" if delta > 0 else "left"
    if a < 20:
        return "straight"
    if a < 55:
        return f"slight_{side}"
    if a < 135:
        return side
    if a < 170:
        return f"sharp_{side}"
    return "uturn"


def turn_phrase(kind: str, street: str, lang: str = "en") -> str:
    turn = say(f"turn_{kind}", lang)
    return say("onto", lang, turn=turn, street=street) if street else turn


# --------------------------------------------------------------------------
# Map and routing
# --------------------------------------------------------------------------
@dataclass
class Maneuver:
    at: float              # metres along the route
    kind: str              # left, right, slight_left, ..., straight (name change), crossing, steps
    street: str = ""
    hazard: bool = False
    said: set = field(default_factory=set)


@dataclass
class Route:
    pts: list              # [(lat, lon)]
    seg_names: list        # name of each segment (len(pts) - 1)
    seg_flags: list        # "", "steps", "crossing"
    pt_deg: list           # graph degree of each point (0 for snapped ends)
    pt_flags: list         # "" or "crossing"
    proj: Proj
    maneuvers: list = field(default_factory=list)

    def __post_init__(self):
        self.xy = [self.proj.xy(p) for p in self.pts]
        self.cum = [0.0]
        for a, b in zip(self.xy, self.xy[1:]):
            self.cum.append(self.cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        if not self.maneuvers:
            self.maneuvers = build_maneuvers(self)

    @property
    def length(self) -> float:
        return self.cum[-1]

    def seg_at(self, along: float) -> int:
        for i in range(len(self.cum) - 1):
            if along <= self.cum[i + 1]:
                return i
        return max(0, len(self.cum) - 2)

    def point_at(self, along: float):
        along = max(0.0, min(self.length, along))
        i = self.seg_at(along)
        seg = self.cum[i + 1] - self.cum[i]
        t = 0.0 if seg == 0 else (along - self.cum[i]) / seg
        (ax, ay), (bx, by) = self.xy[i], self.xy[i + 1]
        return self.proj.ll(ax + t * (bx - ax), ay + t * (by - ay))

    def bearing_at(self, along: float, span: float = 10.0) -> float:
        a = self.point_at(max(0.0, min(along, self.length - 0.5)))
        b = self.point_at(min(self.length, along + span))
        if haversine(a, b) < 0.5:
            a = self.point_at(max(0.0, along - span))
        return bearing(a, b)

    def project(self, p, hint: float | None = None, back: float = 40.0, ahead: float = 250.0):
        """(distance to route, metres along it) for point p. With a hint (last position
        along the route) only nearby segments count, so loops don't confuse progress."""
        q = self.proj.xy(p)
        best = None
        for i in range(len(self.xy) - 1):
            if hint is not None and (self.cum[i + 1] < hint - back or self.cum[i] > hint + ahead):
                continue
            d, t = point_segment(q, self.xy[i], self.xy[i + 1])
            if best is None or d < best[0] - 1e-9:
                best = (d, self.cum[i] + t * (self.cum[i + 1] - self.cum[i]))
        if best is None or (hint is not None and best[0] > OFF_ROUTE_M):
            glob = self.project(p) if hint is not None else best
            if best is None or (glob and glob[0] < best[0]):
                best = glob
        return best

    def street_at(self, along: float) -> str:
        return self.seg_names[self.seg_at(along)] if self.seg_names else ""


def build_maneuvers(route: Route) -> list[Maneuver]:
    """Turns at junctions (>= 35 deg) or anywhere sharp (>= 60 deg), street-name changes
    at junctions, and hazards (start of steps or a crossing). Close ones (< 8 m) merge."""
    out: list[Maneuver] = []
    n = len(route.pts)
    for i in range(1, n - 1):
        at = route.cum[i]
        b_in = bearing(route.point_at(max(0.0, at - 10)), route.pts[i])
        b_out = bearing(route.pts[i], route.point_at(min(route.length, at + 10)))
        if haversine(route.point_at(max(0.0, at - 10)), route.pts[i]) < 0.5 or \
                haversine(route.pts[i], route.point_at(min(route.length, at + 10))) < 0.5:
            continue
        delta = ang_diff(b_in, b_out)
        junction = route.pt_deg[i] >= 3
        name_in, name_out = route.seg_names[i - 1], route.seg_names[i]
        kind = turn_type(delta)
        if abs(delta) >= 60 or (junction and abs(delta) >= 35):
            out.append(Maneuver(at, kind, name_out))
        elif junction and name_out and name_out != name_in:
            out.append(Maneuver(at, "straight" if kind == "straight" else kind, name_out))
    for i in range(len(route.seg_flags)):
        f = route.seg_flags[i]
        if f and (i == 0 or route.seg_flags[i - 1] != f):
            out.append(Maneuver(route.cum[i], f, route.seg_names[i], hazard=True))
    for i in range(1, n - 1):
        if route.pt_flags[i] == "crossing" and route.pt_deg[i] >= 3 and \
                route.seg_names[i - 1] != route.seg_names[i]:
            if not any(m.hazard and abs(m.at - route.cum[i]) < 8 for m in out):
                out.append(Maneuver(route.cum[i], "crossing", route.seg_names[i], hazard=True))
    out.sort(key=lambda m: (m.at, not m.hazard))
    merged: list[Maneuver] = []
    for m in out:
        prev = next((x for x in reversed(merged) if x.hazard == m.hazard), None)
        if prev is not None and m.at - prev.at < 8 and not m.hazard:
            # keep the stronger turn, the later street name
            if _turn_rank(m.kind) >= _turn_rank(prev.kind):
                prev.kind = m.kind
            prev.street = m.street or prev.street
            continue
        merged.append(m)
    return merged


def _turn_rank(kind: str) -> int:
    return {"straight": 0, "slight_left": 1, "slight_right": 1, "left": 2, "right": 2,
            "sharp_left": 3, "sharp_right": 3, "uturn": 4}.get(kind, 0)


class OutdoorMap:
    """A downloaded area: walking graph + place index, with a grid index for snapping."""

    CELL = 60.0

    def __init__(self, graph: dict, places: list[dict], meta: dict | None = None):
        self.meta = meta or {}
        self.nodes = [tuple(p) for p in graph["nodes"]]
        self.edges = [tuple(e) for e in graph["edges"]]
        self.names = graph.get("names", [""])
        self.node_flags = {int(k): v for k, v in graph.get("node_flags", {}).items()}
        self.places = places
        if self.nodes:
            lat0 = sum(p[0] for p in self.nodes) / len(self.nodes)
            lon0 = sum(p[1] for p in self.nodes) / len(self.nodes)
        elif places:
            lat0, lon0 = places[0]["lat"], places[0]["lon"]
        else:
            lat0, lon0 = 0.0, 0.0
        self.proj = Proj(lat0, lon0)
        self.xy = [self.proj.xy(p) for p in self.nodes]
        self.adj: dict[int, list] = {}
        self.pair: dict[tuple, int] = {}
        for k, (u, v, length, _ni, _f) in enumerate(self.edges):
            self.adj.setdefault(u, []).append((v, length, k))
            self.adj.setdefault(v, []).append((u, length, k))
            for key in ((u, v), (v, u)):
                if key not in self.pair or self.edges[self.pair[key]][2] > length:
                    self.pair[key] = k
        # connected components: a route can only use the walker's own component
        self.comp: dict[int, int] = {}
        sizes: dict[int, int] = {}
        for s0 in self.adj:
            if s0 in self.comp:
                continue
            cid, stack = len(sizes), [s0]
            self.comp[s0] = cid
            sizes[cid] = 0
            while stack:
                n = stack.pop()
                sizes[cid] += 1
                for m, _l, _k in self.adj[n]:
                    if m not in self.comp:
                        self.comp[m] = cid
                        stack.append(m)
        self.main_comp = max(sizes, key=sizes.get) if sizes else 0
        self.grid: dict[tuple, list] = {}
        for k, (u, v, *_r) in enumerate(self.edges):
            (x1, y1), (x2, y2) = self.xy[u], self.xy[v]
            for gx in range(int(math.floor(min(x1, x2) / self.CELL)), int(math.floor(max(x1, x2) / self.CELL)) + 1):
                for gy in range(int(math.floor(min(y1, y2) / self.CELL)), int(math.floor(max(y1, y2) / self.CELL)) + 1):
                    self.grid.setdefault((gx, gy), []).append(k)

    @classmethod
    def load(cls, folder: str | Path) -> "OutdoorMap":
        d = Path(folder)
        graph = json.loads((d / "graph.json").read_text(encoding="utf-8"))
        places = json.loads((d / "places.json").read_text(encoding="utf-8"))
        meta_p = d / "meta.json"
        meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
        return cls(graph, places, meta)

    @property
    def name(self) -> str:
        return self.meta.get("name", "map")

    def contains(self, p, margin_m: float = 300.0) -> bool:
        b = self.meta.get("bbox")
        if not b:
            return bool(self.nodes) and self.nearest_edge(p, max_m=margin_m) is not None
        s, w, n, e = b
        dlat = margin_m / 111320.0
        dlon = margin_m / (111320.0 * max(0.01, math.cos(math.radians(p[0]))))
        return s - dlat <= p[0] <= n + dlat and w - dlon <= p[1] <= e + dlon

    def degree(self, node: int) -> int:
        return len(self.adj.get(node, []))

    def edge_name(self, k: int) -> str:
        return self.names[self.edges[k][3]] if self.edges[k][3] < len(self.names) else ""

    def nearest_edge(self, p, max_m: float = 500.0, named: bool = False, comp: int | None = None):
        """(edge index, t along u->v, distance m, snapped (lat, lon)) or None."""
        q = self.proj.xy(p)
        cx, cy = int(math.floor(q[0] / self.CELL)), int(math.floor(q[1] / self.CELL))
        best = None
        ring = 0
        max_ring = int(max_m / self.CELL) + 1
        seen = set()
        while ring <= max_ring:
            for gx in range(cx - ring, cx + ring + 1):
                for gy in range(cy - ring, cy + ring + 1):
                    if max(abs(gx - cx), abs(gy - cy)) != ring:
                        continue
                    for k in self.grid.get((gx, gy), ()):
                        if k in seen:
                            continue
                        seen.add(k)
                        if named and not self.edge_name(k):
                            continue
                        if comp is not None and self.comp.get(self.edges[k][0]) != comp:
                            continue
                        u, v = self.edges[k][0], self.edges[k][1]
                        d, t = point_segment(q, self.xy[u], self.xy[v])
                        if best is None or d < best[2]:
                            best = (k, t, d)
            # anything found within the rings searched so far is final once the
            # next ring can't be closer
            if best is not None and best[2] <= ring * self.CELL:
                break
            ring += 1
        if best is None or best[2] > max_m:
            return None
        k, t, d = best
        u, v = self.edges[k][0], self.edges[k][1]
        x = self.xy[u][0] + t * (self.xy[v][0] - self.xy[u][0])
        y = self.xy[u][1] + t * (self.xy[v][1] - self.xy[u][1])
        return k, t, d, self.proj.ll(x, y)

    def route(self, a, b, max_snap_m: float = 300.0) -> Route | None:
        """Shortest walking route from point a to point b (A* over the graph). If the
        nearest paths are not connected (a stray path piece), both ends snap to the
        main network instead."""
        sa = self.nearest_edge(a, max_snap_m)
        sb = self.nearest_edge(b, max_snap_m)
        if sa is None or sb is None:
            return None
        ca, cb = self.comp.get(self.edges[sa[0]][0]), self.comp.get(self.edges[sb[0]][0])
        if ca != cb:
            sa = sa if ca == self.main_comp else self.nearest_edge(a, max_snap_m, comp=self.main_comp)
            sb = sb if cb == self.main_comp else self.nearest_edge(b, max_snap_m, comp=self.main_comp)
            if sa is None or sb is None:
                return None
        ka, ta, _da, pa = sa
        kb, tb, _db, pb = sb
        ua, va, la, *_ = self.edges[ka]
        ub, vb, lb, *_ = self.edges[kb]
        if ka == kb:
            return self._make_route([pa, pb], [ka], [])
        start = {ua: ta * la, va: (1 - ta) * la}
        goal = {ub: tb * lb, vb: (1 - tb) * lb}
        g = dict(start)
        came: dict[int, int] = {}
        heap = [(c + haversine(self.nodes[n], pb), c, n) for n, c in start.items()]
        heapq.heapify(heap)
        best_total, best_node = math.inf, None
        closed = set()
        while heap:
            f, c, n = heapq.heappop(heap)
            if f >= best_total:
                break
            if n in closed:
                continue
            closed.add(n)
            if n in goal and c + goal[n] < best_total:
                best_total, best_node = c + goal[n], n
            for m, length, k in self.adj.get(n, ()):
                flag = self.edges[k][4]
                cost = length * (1.3 if flag == "steps" else 1.1 if flag == "crossing" else 1.0)
                nc = c + cost
                if nc < g.get(m, math.inf):
                    g[m] = nc
                    came[m] = n
                    heapq.heappush(heap, (nc + haversine(self.nodes[m], pb), nc, m))
        if best_node is None:
            return None
        path = [best_node]
        while path[-1] in came:
            path.append(came[path[-1]])
        path.reverse()
        pts = [pa] + [self.nodes[n] for n in path] + [pb]
        mid_edges = [self.pair[(x, y)] for x, y in zip(path, path[1:])]
        return self._make_route(pts, [ka] + mid_edges + [kb], [None] + path + [None])

    def _make_route(self, pts, edge_ids, node_ids) -> Route:
        if not node_ids:
            node_ids = [None] * len(pts)
        # drop zero-length steps (a snapped end sitting on a node)
        keep_pts, keep_edges, keep_nodes = [pts[0]], [], [node_ids[0]]
        for i in range(1, len(pts)):
            if haversine(keep_pts[-1], pts[i]) < 0.5:
                if node_ids[i] is not None:
                    keep_nodes[-1] = node_ids[i]
                continue
            keep_pts.append(pts[i])
            keep_edges.append(edge_ids[i - 1])
            keep_nodes.append(node_ids[i])
        if len(keep_pts) == 1:          # start == goal
            keep_pts.append(keep_pts[0])
            keep_edges.append(edge_ids[0])
            keep_nodes.append(None)
        return Route(
            pts=keep_pts,
            seg_names=[self.edge_name(k) for k in keep_edges],
            seg_flags=[self.edges[k][4] for k in keep_edges],
            pt_deg=[self.degree(n) if n is not None else 0 for n in keep_nodes],
            pt_flags=[self.node_flags.get(n, "") if n is not None else "" for n in keep_nodes],
            proj=self.proj)

    def street_at(self, p, max_m: float = 40.0) -> str | None:
        """Name of the nearest named path within max_m, '' for an unnamed one, None if off map."""
        near = self.nearest_edge(p, max_m)
        if near is None:
            return None
        if self.edge_name(near[0]):
            return self.edge_name(near[0])
        named = self.nearest_edge(p, min(max_m, 25.0), named=True)
        return self.edge_name(named[0]) if named else ""

    def nearest_place(self, p, max_m: float = 200.0, exclude_kinds=("entrance",)):
        best = None
        for pl in self.places:
            if pl.get("kind") in exclude_kinds or not pl.get("names"):
                continue
            d = haversine(p, (pl["lat"], pl["lon"]))
            if d <= max_m and (best is None or d < best[0]):
                best = (d, pl)
        return best


# --------------------------------------------------------------------------
# Place search
# --------------------------------------------------------------------------
_STOP = {"the", "a", "an", "of", "le", "la", "les", "l", "de", "du", "des", "d", "un", "une", "el", "los", "las",
         "der", "die", "das", "to"}


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold().replace("'", " ").replace("’", " ")
    s = re.sub(r"[^\w]+", " ", s, flags=re.UNICODE)
    return " ".join(w for w in s.split() if w not in _STOP)


def name_score(query: str, name: str) -> float:
    """0..1 how well a spoken place name matches a map name (any script)."""
    qn, nn = normalize(query), normalize(name)
    if not qn or not nn:
        return 0.0
    if qn == nn:
        return 1.0
    if qn.replace(" ", "") == nn.replace(" ", ""):
        return 0.97
    qt, nt = qn.split(), nn.split()
    best_tok = []
    for a in qt:
        best_tok.append(max(SequenceMatcher(None, a, b).ratio() for b in nt))
    matched = [x for x in best_tok if x >= 0.8]
    cover_q = len(matched) / len(qt)
    cover_n = min(1.0, len(matched) / len(nt))
    quality = (sum(matched) / len(matched)) if matched else 0.0
    tok = (0.6 * cover_q + 0.3 * cover_n + (0.05 if cover_q == 1 else 0.0)) * (0.7 + 0.3 * quality)
    whole = SequenceMatcher(None, qn, nn).ratio() * 0.95
    return round(max(tok, whole), 4)


def place_names(place: dict) -> list[str]:
    return [v for v in place.get("names", {}).values() if v]


def display_name(place: dict, lang: str = "en") -> str:
    names = place.get("names", {})
    return names.get(f"name:{lang2(lang)}") or names.get("name") or next(iter(names.values()), "")


def search_places(query: str, places: list[dict], pos=None, min_score: float = 0.6, limit: int = 5):
    """[(score, place)] best first. Every name variant counts (name, name:xx, alt_name, ref);
    near places win ties."""
    out = []
    for pl in places:
        if not pl.get("names"):
            continue
        s = max((name_score(query, n) for n in place_names(pl)), default=0.0)
        ref = pl["names"].get("ref")
        if ref and normalize(ref) == normalize(query):
            s = 1.0
        if s >= min_score:
            d = haversine(pos, (pl["lat"], pl["lon"])) if pos else 0.0
            out.append((s, d, pl))
    out.sort(key=lambda x: (-x[0], x[1]))
    return [(s, pl) for s, _d, pl in out[:limit]]


def choose_or_ask(results, margin: float = 0.12):
    """('none', []), ('one', [place]) or ('ask', [up to 3 places])."""
    if not results:
        return "none", []
    if len(results) == 1 or results[0][0] - results[1][0] >= margin:
        return "one", [results[0][1]]
    top = results[0][0]
    return "ask", [pl for s, pl in results[:3] if top - s < 0.3]


def target_point(place: dict):
    """Where to walk to: the main mapped entrance of a building, else the place itself."""
    ents = place.get("entrances") or []
    if ents:
        return ents[0]["lat"], ents[0]["lon"]
    return place["lat"], place["lon"]


# --------------------------------------------------------------------------
# GPS smoothing
# --------------------------------------------------------------------------
class GpsSmoother:
    """Weighted average of the last N fixes: newer and more accurate fixes count more.
    A fix far from the estimate (a real jump, e.g. after a tunnel) restarts the average."""

    def __init__(self, n: int = 5, jump_m: float = 60.0, max_age_s: float = 15.0):
        self.n, self.jump_m, self.max_age_s = n, jump_m, max_age_s
        self.fixes: list[tuple] = []     # (t, lat, lon, acc)
        self.estimate = None

    def add(self, lat: float, lon: float, acc: float | None = None, t: float = 0.0):
        acc = max(3.0, float(acc) if acc else 10.0)
        if self.estimate is not None and self.fixes:
            far = haversine(self.estimate, (lat, lon))
            if far > max(self.jump_m, 2 * acc):
                self.fixes = []
        self.fixes = [f for f in self.fixes if t - f[0] <= self.max_age_s]
        self.fixes.append((t, lat, lon, acc))
        self.fixes = self.fixes[-self.n:]
        wsum = la = lo = 0.0
        for age, (_t, a, b, c) in enumerate(reversed(self.fixes)):
            w = (0.6 ** age) / (c * c)
            wsum += w
            la += w * a
            lo += w * b
        self.estimate = (la / wsum, lo / wsum)
        return self.estimate

    def reset(self):
        self.fixes, self.estimate = [], None


# --------------------------------------------------------------------------
# The guide
# --------------------------------------------------------------------------
class OutdoorGuide:
    """Turn-by-turn walking guidance on one OutdoorMap. Every method returns a list of
    {"text", "event", ...} to speak (as guide lines: hazard alerts still interrupt them)."""

    def __init__(self, omap: OutdoorMap, lang: str = "en", off_route_m: float = OFF_ROUTE_M,
                 arrive_m: float = ARRIVE_M, silence_s: float = SILENCE_MAX_S):
        self.map = omap
        self.lang = lang
        self.off_route_m, self.arrive_m, self.silence_s = off_route_m, arrive_m, silence_s
        self.smoother = GpsSmoother()
        self.active = False
        self.place: dict | None = None
        self.target = None
        self.route: Route | None = None
        self.along = 0.0
        self.off_count = 0
        self.reroutes = 0
        self.arrived = False
        self.pos = None
        self.acc = None
        self.heading: float | None = None
        self.fix_t = -1e9
        self.last_spoken = -1e9
        self.last_facing = -1e9
        self.last_weak = -1e9
        self.misaligned_since: float | None = None

    # -- state ------------------------------------------------------------
    def note_spoken(self, now: float):
        self.last_spoken = now

    def stop(self):
        self.active = False
        self.route = None

    def set_heading(self, heading: float | None):
        if heading is not None:
            self.heading = float(heading) % 360

    def add_fix(self, lat: float, lon: float, acc: float | None, now: float):
        self.acc = acc
        self.fix_t = now
        self.pos = self.smoother.add(lat, lon, acc, now)
        return self.pos

    def place_name(self) -> str:
        return display_name(self.place, self.lang) if self.place else ""

    def _out(self, text: str, event: str, now: float, **extra) -> dict:
        self.last_spoken = now
        if event in ("out_start", "out_reroute", "out_turn"):
            self.misaligned_since = None
        return {"text": text, "event": event, **extra}

    # -- start / re-route -----------------------------------------------
    def start(self, place: dict, now: float) -> list[dict]:
        self.place = place
        self.target = target_point(place)
        self.active, self.arrived, self.reroutes, self.off_count = True, False, 0, 0
        if self.pos is None:
            return [self._out(say("no_fix", self.lang), "out_no_fix", now)]
        if haversine(self.pos, self.target) <= self.arrive_m:
            return self._arrive(now)
        self.route = self.map.route(self.pos, self.target)
        if self.route is None:
            self.active = False
            return [self._out(say("no_route", self.lang, place=self.place_name()), "out_no_route", now)]
        self.along = 0.0
        first = self.first_instruction()
        text = say("start", self.lang, place=self.place_name(), dist=dist_words(self.route.length + 1, self.lang),
                   first=first)
        return [self._out(text, "out_start", now, length_m=round(self.route.length))]

    def first_instruction(self) -> str:
        r = self.route
        street = r.street_at(min(r.length, self.along + 5)) or say("this_path", self.lang)
        brg = r.bearing_at(self.along)
        if self.heading is None:
            return say("first_cardinal", self.lang, cardinal=cardinal(brg, self.lang), street=street)
        rel = ang_diff(self.heading, brg)
        if abs(rel) < 15:
            return say("first_ahead", self.lang, street=street)
        if abs(rel) > 165:
            return say("first_behind", self.lang, street=street)
        return say("first_clock", self.lang, clock=clock_words(rel, self.lang), street=street)

    def _reroute(self, now: float) -> list[dict]:
        self.reroutes += 1
        self.off_count = 0
        r = self.map.route(self.pos, self.target)
        if r is None:
            self.route = None
            return [self._out(say("reroute_fail", self.lang), "out_reroute_fail", now)]
        self.route, self.along = r, 0.0
        return [self._out(say("off_route", self.lang) + " " + self.first_instruction(), "out_reroute", now,
                          length_m=round(r.length))]

    # -- arrival ----------------------------------------------------------
    def _arrive(self, now: float) -> list[dict]:
        self.arrived, self.active = True, False
        d = haversine(self.pos, self.target) if self.pos else 0.0
        name = self.place_name()
        if d <= self.arrive_m or self.pos is None:
            text = say("arrived", self.lang, place=name)
        else:
            brg = bearing(self.pos, self.target)
            where = clock_words(ang_diff(self.heading, brg), self.lang) if self.heading is not None \
                else cardinal(brg, self.lang)
            text = say("arrived_dir", self.lang, place=name, where=where, dist=dist_words(d, self.lang))
        return [self._out(text, "out_arrived", now, place=self.place, building=self.place.get("kind") == "building")]

    # -- updates ----------------------------------------------------------
    def update(self, lat: float, lon: float, acc: float | None, now: float, heading: float | None = None):
        self.set_heading(heading)
        self.add_fix(lat, lon, acc, now)
        if not self.active:
            return []
        if self.route is None:                   # started before the first fix
            return self.start(self.place, now)
        out: list[dict] = []
        if acc is not None and acc > WEAK_GPS_M:
            if now - self.last_weak > 20:
                self.last_weak = now
                out.append(self._out(say("weak_gps", self.lang), "out_weak_gps", now))
            return out
        if haversine(self.pos, self.target) <= self.arrive_m:
            return self._arrive(now)
        dist, along = self.route.project(self.pos, hint=self.along)
        if dist > self.off_route_m:
            self.off_count += 1
            if self.off_count >= OFF_ROUTE_FIXES:
                return self._reroute(now)
            return out
        self.off_count = 0
        if along > self.along:          # GPS wobble backwards doesn't undo progress
            self.along = along
        remaining = self.route.length - self.along
        if remaining <= min(self.arrive_m, 10.0) or (remaining <= self.arrive_m and
                                                      haversine(self.pos, self.target) <= 2 * self.arrive_m):
            return self._arrive(now)
        out += self._announce(now)
        return out

    def _announce(self, now: float) -> list[dict]:
        out = []
        for m in self.route.maneuvers:
            ahead = m.at - self.along
            if ahead < -5:
                continue
            if m.hazard:
                if ahead <= HAZARD_WARN_M and "warn" not in m.said:
                    m.said.add("warn")
                    out.append(self._out(say(m.kind, self.lang, dist=dist_words(max(ahead, 5), self.lang)),
                                         f"out_{m.kind}", now))
                continue
            if ahead > ANNOUNCE_FAR_M:
                break
            phrase = turn_phrase(m.kind, m.street, self.lang)
            if ahead <= ANNOUNCE_NOW_M and "now" not in m.said:
                m.said.update({"now", "far"})
                text = say("now", self.lang, turn=phrase)
                out.append(self._out(text[0].upper() + text[1:], "out_turn", now, turn=m.kind))
            elif ahead > ANNOUNCE_NOW_M + 5 and "far" not in m.said:
                m.said.add("far")
                out.append(self._out(say("in_dist", self.lang, dist=dist_words(ahead, self.lang), turn=phrase),
                                     "out_turn_soon", now, turn=m.kind))
            break       # only the next turn
        return out

    def next_turn(self):
        if not self.route:
            return None
        return next((m for m in self.route.maneuvers if not m.hazard and m.at - self.along > 0), None)

    def tick(self, now: float) -> list[dict]:
        """Called about twice a second: silence guard, facing check, stale GPS."""
        if not self.active or self.route is None:
            return []
        if now - self.fix_t > STALE_FIX_S and now - self.last_weak > 20:
            self.last_weak = now
            return [self._out(say("weak_gps", self.lang), "out_weak_gps", now)]
        rel = ang_diff(self.heading, self.route.bearing_at(self.along)) if self.heading is not None else 0.0
        if abs(rel) <= 50:
            self.misaligned_since = None
        elif self.misaligned_since is None:
            self.misaligned_since = now
        # people need a moment to turn: only speak if the mismatch lasts
        if self.misaligned_since is not None and now - self.misaligned_since >= FACING_AFTER_S and \
                now - self.last_facing > FACING_COOLDOWN_S:
            if abs(rel) > 120:
                self.last_facing = now
                return [self._out(say("facing_away", self.lang), "out_facing_away", now)]
            if abs(rel) > 50:
                self.last_facing = now
                return [self._out(say("bear", self.lang, clock=clock_words(rel, self.lang)), "out_bear", now)]
        if now - self.last_spoken >= self.silence_s:
            nt = self.next_turn()
            if nt is not None:
                text = say("keep", self.lang, dist=dist_words(nt.at - self.along, self.lang))
            else:
                text = say("keep_dest", self.lang, dist=dist_words(self.route.length - self.along, self.lang),
                           place=self.place_name())
            return [self._out(text, "out_keep", now)]
        return []

    def where(self, now: float | None = None) -> str:
        """'You're on Main Road. Campus Bookshop is at 2 o'clock, about 20 metres.'"""
        if self.pos is None:
            return say("no_fix", self.lang)
        street = self.map.street_at(self.pos)
        if street is None:
            parts = [say("where_none", self.lang)]
        elif street:
            parts = [say("where_street", self.lang, street=street)]
        else:
            parts = [say("where_unknown_street", self.lang)]
        near = self.map.nearest_place(self.pos)
        if near:
            d, pl = near
            brg = bearing(self.pos, (pl["lat"], pl["lon"]))
            where = clock_words(ang_diff(self.heading, brg), self.lang) if self.heading is not None \
                else cardinal(brg, self.lang)
            parts.append(say("where_place", self.lang, place=display_name(pl, self.lang), where=where,
                             dist=dist_words(d, self.lang)))
        return " ".join(parts)

    def describe_choices(self, places: list[dict]) -> str:
        items = []
        for i, pl in enumerate(places, 1):
            if self.pos is not None:
                d = haversine(self.pos, (pl["lat"], pl["lon"]))
                dist, direction = dist_words(d, self.lang), cardinal(bearing(self.pos, (pl["lat"], pl["lon"])),
                                                                     self.lang)
            else:
                dist, direction = "", ""
            items.append(say("choice_item", self.lang, i=i, name=display_name(pl, self.lang), dist=dist,
                             dir=direction).rstrip(", "))
        return say("choices", self.lang, n=len(places), items=". ".join(items))


# --------------------------------------------------------------------------
# Several stored areas
# --------------------------------------------------------------------------
class MapStore:
    """All areas under maps/. The bundled fictional sample is used only in demo mode
    (or with MAP_SAMPLE=1), so it never shadows a real map."""

    def __init__(self, maps_dir: str | Path, include_sample: bool = False):
        self.dir = Path(maps_dir)
        self.include_sample = include_sample
        self._cache: dict[str, OutdoorMap] = {}

    def areas(self) -> list[dict]:
        out = []
        for m in sorted(self.dir.glob("*/meta.json")):
            if m.parent.name == "sample" and not self.include_sample:
                continue
            try:
                meta = json.loads(m.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            meta["folder"] = str(m.parent)
            out.append(meta)
        return out

    def load(self, meta: dict) -> OutdoorMap:
        key = meta["folder"]
        if key not in self._cache:
            self._cache[key] = OutdoorMap.load(key)
        return self._cache[key]

    def for_position(self, p) -> OutdoorMap | None:
        """The area containing p (smallest first), or the only area when p is unknown."""
        areas = self.areas()
        if p is None:
            return self.load(areas[0]) if len(areas) == 1 else None
        inside = []
        for meta in areas:
            b = meta.get("bbox")
            if b:
                margin = 300.0 / 111320.0
                if b[0] - margin <= p[0] <= b[2] + margin and b[1] - margin <= p[1] <= b[3] + margin:
                    inside.append(((b[2] - b[0]) * (b[3] - b[1]), meta))
        if not inside:
            return None
        inside.sort(key=lambda x: x[0])
        return self.load(inside[0][1])

    def names(self) -> list[str]:
        return [m.get("name", m.get("slug", "?")) for m in self.areas()]


# --------------------------------------------------------------------------
# Demo walker: fake GPS for DEMO_MODE (follows the route, misses the first turn)
# --------------------------------------------------------------------------
class DemoWalker:
    """Walks the guide's current route at `speed` m/s with GPS noise. It overshoots the
    first turn by `overshoot_m` (as a person who missed it would) to show re-routing."""

    def __init__(self, start, speed: float = 4.0, noise_m: float = 3.0, overshoot_m: float = 45.0, seed: int = 7):
        self.pos = tuple(start)
        self.speed, self.noise_m, self.overshoot_m = speed, noise_m, overshoot_m
        self.heading = 90.0
        self.rng = random.Random(seed)
        self.overshoot_left = 0.0
        self.overshot = overshoot_m <= 0
        self.wait_route = None
        self.along = 0.0
        self.route_id = None

    def step(self, dt: float, guide: OutdoorGuide):
        r = guide.route if guide is not None and guide.active else None
        move = self.speed * dt
        if r is not None and id(r) != self.route_id:
            self.route_id = id(r)
            self.along = r.project(self.pos)[1]
        if self.overshoot_left > 0:
            d = min(move, self.overshoot_left)
            self.pos = destination(self.pos, self.heading, d)
            self.overshoot_left -= d
        elif r is not None and self.wait_route is not None and r is self.wait_route:
            pass                                   # stand still until the guide re-routes
        elif r is not None:
            self.wait_route = None
            turn = next((m for m in r.maneuvers if not m.hazard and m.kind in ("left", "right") and m.at >= 30),
                        None)
            target = self.along + move
            if not self.overshot and turn is not None and target >= turn.at:
                self.pos = r.point_at(turn.at)
                self.heading = r.bearing_at(max(0.0, turn.at - 12), 10)
                self.overshot = True
                self.overshoot_left = self.overshoot_m
                self.wait_route = r
            else:
                self.along = min(r.length, target)
                self.pos = r.point_at(self.along)
                self.heading = r.bearing_at(self.along)
        ang = self.rng.uniform(0, 360)
        dist = abs(self.rng.gauss(0, self.noise_m / 2)) if self.noise_m else 0.0
        lat, lon = destination(self.pos, ang, dist)
        return lat, lon, max(4.0, self.noise_m * 1.5), self.heading


def sample_map_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "maps" / "sample"


def check_area(folder: str, query: str) -> None:
    """python -m server.outdoor maps/<area> "<place>": is the place on this map?"""
    m = OutdoorMap.load(folder)
    print(f"Map: {m.name}: {len(m.nodes)} path points, {len(m.edges)} segments, {len(m.places)} places")
    res = search_places(query, m.places)
    if not res:
        print(f"  {query!r}: not found. Check the name on openstreetmap.org, or try another spelling.")
        return
    how, _ = choose_or_ask(res)
    print(f"  {query!r}: {'clear match' if how == 'one' else 'several matches, the user will be asked to choose'}")
    lat0, lon0 = m.proj.lat0, m.proj.lon0
    for s, p in res[:3]:
        ents = p.get("entrances") or []
        r = m.route((lat0, lon0), target_point(p))
        print(f"   {s:.2f}  {display_name(p)} [{p['kind']}]  names: {', '.join(place_names(p))}")
        print(f"         entrance mapped: {'yes' if ents else 'no (route ends near the middle of the building)'}; "
              f"route from map centre: {f'{r.length:.0f} m, {len(r.maneuvers)} instructions' if r else 'none'}")


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 3:
        check_area(sys.argv[1], " ".join(sys.argv[2:]))
        raise SystemExit
    d = sample_map_dir()
    if not (d / "graph.json").exists():
        raise SystemExit("No sample map. Run: python scripts/make_sample_map.py")
    m = OutdoorMap.load(d)
    print(f"Map: {m.name}: {len(m.nodes)} points, {len(m.edges)} segments, {len(m.places)} places")
    for q in ("library", "faculty of engineering", "Bibliothèque principale", "كلية الهندسة", "engineering"):
        res = search_places(q, m.places)
        print(f"  search {q!r}: {[(round(s, 2), display_name(p)) for s, p in res[:3]]} -> {choose_or_ask(res)[0]}")
    start = tuple(m.meta.get("demo_start") or m.nodes[0])
    guide = OutdoorGuide(m, "en")
    walker = DemoWalker(start, speed=4.0)
    lat, lon, acc, hd = walker.step(0, guide)
    guide.update(lat, lon, acc, 0.0, hd)
    print("  where:", guide.where())
    dest = search_places("Faculty of Engineering", m.places)[0][1]
    t = 0.0
    for o in guide.start(dest, t):
        print(f"  [{t:5.1f}s] {o['text']}")
    while guide.active and t < 600:
        t += 1.0
        lat, lon, acc, hd = walker.step(1.0, guide)
        for o in guide.update(lat, lon, acc, t, hd) + guide.tick(t):
            print(f"  [{t:5.1f}s] {o['text']}")
    print(f"  re-routes: {guide.reroutes}, arrived: {guide.arrived}")
