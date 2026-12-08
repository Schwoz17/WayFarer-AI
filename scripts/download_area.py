"""Download an OpenStreetMap area for the offline outdoor leg (run this with internet, at home).

    python scripts/download_area.py "University of Lagos, Akoka"
    python scripts/download_area.py "Gare de Lyon, Paris" --radius 800
    python scripts/download_area.py 6.510,3.385,6.525,3.400 --name unilag     (south,west,north,east)
    python scripts/download_area.py --list

Saves maps/<area>/graph.json (walking paths), places.json (named buildings,
entrances, gates, bus stops, shops, amenities) and meta.json. Any number of
areas can be stored; the server picks the one you are standing in. At run time
nothing touches the internet.

Data: (c) OpenStreetMap contributors, ODbL. Geocoding: Nominatim. Paths and
places: the Overpass API. Uses only the Python standard library; if osmnx is
installed it is used for geocoding instead of calling Nominatim directly.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAPS_DIR = ROOT / "maps"
OVERPASS_URLS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "WayfarerAI-offline-map-downloader/1.0"
MAX_AREA_KM2 = 30.0

# Same walkable-path filter as osmnx's "walk" network type.
WALK_FILTER = ('["highway"]["area"!~"yes"]["access"!~"private"]'
               '["highway"!~"abandoned|bus_guideway|construction|cycleway|motor|no|planned|platform|proposed|raceway|razed"]'
               '["foot"!~"no"]["service"!~"private"]')
NAME_KEYS = re.compile(r"^(name(:[a-z]{2,3}(-[A-Za-z]+)?)?|alt_name|official_name|short_name|old_name|loc_name)$")


# --------------------------------------------------------------------------
# Pure helpers (unit-tested)
# --------------------------------------------------------------------------
def parse_bbox(s: str) -> tuple[float, float, float, float] | None:
    """'south,west,north,east' -> floats, or None if s is a place name."""
    parts = [p.strip() for p in s.split(",")]
    if len(parts) != 4:
        return None
    try:
        south, west, north, east = (float(p) for p in parts)
    except ValueError:
        return None
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("bbox must be south,west,north,east with south<north and west<east")
    return south, west, north, east


def bbox_area_km2(b) -> float:
    s, w, n, e = b
    h = (n - s) * 111.32
    wd = (e - w) * 111.32 * math.cos(math.radians((n + s) / 2))
    return abs(h * wd)


def bbox_around(lat: float, lon: float, radius_m: float):
    dlat = radius_m / 111320.0
    dlon = radius_m / (111320.0 * max(0.01, math.cos(math.radians(lat))))
    return lat - dlat, lon - dlon, lat + dlat, lon + dlon


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^\w]+", "-", s.lower(), flags=re.UNICODE).strip("-")
    return s[:60] or "area"


def haversine_m(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(min(1.0, h)))


def overpass_query(b) -> str:
    s, w, n, e = b
    bb = f"{s},{w},{n},{e}"
    return f"""[out:json][timeout:180];
(way{WALK_FILTER}({bb});)->.paths;
.paths out body qt;
node(w.paths)->.pn;
.pn out body qt;
(
  way["building"]["name"]({bb}); relation["building"]["name"]({bb}); way["building"]["ref"]({bb});
  way["amenity"]["name"]({bb}); way["shop"]["name"]({bb}); way["leisure"]["name"]({bb});
  way["tourism"]["name"]({bb}); way["office"]["name"]({bb});
  node["entrance"]({bb}); node["barrier"="gate"]({bb}); node["highway"="bus_stop"]({bb});
  node["public_transport"]["name"]({bb}); node["shop"]["name"]({bb}); node["amenity"]["name"]({bb});
  node["tourism"]["name"]({bb}); node["office"]["name"]({bb}); node["building"]["name"]({bb});
);
out center tags qt;"""


def place_kind(tags: dict) -> str | None:
    if tags.get("highway") == "bus_stop" or tags.get("public_transport") in ("platform", "stop_position", "station"):
        return "bus_stop"
    if "entrance" in tags:
        return "entrance"
    if tags.get("barrier") == "gate":
        return "gate"
    if "building" in tags:
        return "building"
    if "shop" in tags:
        return "shop"
    if "amenity" in tags:
        return "amenity"
    if "tourism" in tags or "leisure" in tags or "office" in tags:
        return "place"
    return None


def names_of(tags: dict) -> dict:
    out = {k: v for k, v in tags.items() if NAME_KEYS.match(k) and v}
    if "ref" in tags and ("building" in tags or "entrance" in tags):
        out["ref"] = tags["ref"]
    return out


def build_graph(elements: list[dict]) -> dict:
    """Overpass JSON elements -> compact walking graph.

    {"nodes": [[lat, lon], ...], "edges": [[u, v, length_m, name_index, flags], ...],
     "names": ["", "Main Road", ...], "node_flags": {"idx": "crossing"}}
    flags: "steps", "crossing" (footway=crossing), or "".
    """
    coords = {e["id"]: (e["lat"], e["lon"]) for e in elements if e.get("type") == "node" and "lat" in e}
    node_tags = {e["id"]: e.get("tags", {}) for e in elements if e.get("type") == "node"}
    idx: dict[int, int] = {}
    nodes: list[list[float]] = []
    names = [""]
    name_idx = {"": 0}
    edges = []
    for way in elements:
        if way.get("type") != "way" or "nodes" not in way or "highway" not in way.get("tags", {}):
            continue
        tags = way["tags"]
        name = tags.get("name") or tags.get("ref") or ""
        if name not in name_idx:
            name_idx[name] = len(names)
            names.append(name)
        flag = "steps" if tags.get("highway") == "steps" else \
            "crossing" if tags.get("footway") == "crossing" or tags.get("highway") == "crossing" else ""
        seq = [n for n in way["nodes"] if n in coords]
        for a, b in zip(seq, seq[1:]):
            if a == b:
                continue
            for n in (a, b):
                if n not in idx:
                    idx[n] = len(nodes)
                    nodes.append([round(coords[n][0], 7), round(coords[n][1], 7)])
            length = round(haversine_m(coords[a], coords[b]), 2)
            edges.append([idx[a], idx[b], length, name_idx[name], flag])
    node_flags = {}
    for osm_id, i in idx.items():
        t = node_tags.get(osm_id, {})
        if t.get("highway") == "crossing" or "crossing" in t:
            node_flags[str(i)] = "crossing"
        elif t.get("highway") == "traffic_signals":
            node_flags[str(i)] = "crossing"
    return {"nodes": nodes, "edges": edges, "names": names, "node_flags": node_flags}


def build_places(elements: list[dict], link_m: float = 80.0) -> list[dict]:
    """Named places (and every entrance) from Overpass JSON. Entrances are attached
    to the nearest building within `link_m` metres, so routes can end at a door."""
    places, entrances = [], []
    seen = set()
    for e in elements:
        tags = e.get("tags") or {}
        kind = place_kind(tags)
        if not kind:
            continue
        if "lat" in e:
            lat, lon = e["lat"], e["lon"]
        elif "center" in e:
            lat, lon = e["center"]["lat"], e["center"]["lon"]
        else:
            continue
        key = (e["type"], e["id"])
        if key in seen:
            continue
        seen.add(key)
        names = names_of(tags)
        p = {"id": f"{e['type'][0]}{e['id']}", "lat": round(lat, 7), "lon": round(lon, 7), "kind": kind,
             "names": names}
        for k in ("amenity", "shop", "building", "entrance", "wheelchair", "addr:street", "addr:housenumber"):
            if k in tags:
                p[k.replace("addr:", "")] = tags[k]
        if kind == "entrance":
            entrances.append(p)
            if not names:
                continue
        elif not names:
            continue
        places.append(p)
    buildings = [p for p in places if p["kind"] == "building"]
    for en in entrances:
        best, best_d = None, link_m
        for b in buildings:
            d = haversine_m((en["lat"], en["lon"]), (b["lat"], b["lon"]))
            if d < best_d:
                best, best_d = b, d
        if best is not None:
            best.setdefault("entrances", []).append(
                {"lat": en["lat"], "lon": en["lon"], "type": en.get("entrance", "yes"),
                 "name": en["names"].get("name", "")})
    for b in buildings:   # main entrance first
        b.get("entrances", []).sort(key=lambda x: 0 if x["type"] == "main" else 1)
    return places


def save_area(name: str, elements: list[dict], bbox, out_dir: Path = MAPS_DIR, source: str = "overpass") -> Path:
    graph = build_graph(elements)
    places = build_places(elements)
    d = out_dir / slugify(name)
    d.mkdir(parents=True, exist_ok=True)
    (d / "graph.json").write_text(json.dumps(graph, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (d / "places.json").write_text(json.dumps(places, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    meta = {"name": name, "slug": d.name, "bbox": list(bbox), "created": time.strftime("%Y-%m-%d %H:%M"),
            "source": source, "nodes": len(graph["nodes"]), "edges": len(graph["edges"]), "places": len(places),
            "attribution": "(c) OpenStreetMap contributors, ODbL 1.0"}
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


def list_areas(out_dir: Path = MAPS_DIR) -> list[dict]:
    out = []
    for m in sorted(out_dir.glob("*/meta.json")):
        try:
            out.append(json.loads(m.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
    return out


# --------------------------------------------------------------------------
# Network (only in this script)
# --------------------------------------------------------------------------
def _get_json(url: str, data: bytes | None = None, timeout: float = 200):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def geocode(query: str, radius_m: float | None = None):
    """Place name -> (display name, bbox). Uses osmnx if installed, else Nominatim directly."""
    try:
        import osmnx as ox      # optional
        gdf = ox.geocode_to_gdf(query)
        w, s, e, n = gdf.total_bounds
        label = str(gdf.iloc[0].get("display_name", query))
        lat, lon = (s + n) / 2, (w + e) / 2
    except ImportError:
        qs = urllib.parse.urlencode({"q": query, "format": "json", "limit": 1})
        res = _get_json(f"{NOMINATIM_URL}?{qs}", timeout=30)
        if not res:
            raise SystemExit(f"Nominatim found nothing for {query!r}. Try a different name or a bbox.")
        r = res[0]
        s, n, w, e = (float(x) for x in r["boundingbox"])
        label, lat, lon = r.get("display_name", query), float(r["lat"]), float(r["lon"])
    if radius_m:
        return label, bbox_around(lat, lon, radius_m)
    b = (s, w, n, e)
    if bbox_area_km2(b) < 0.05:          # a single building: take the streets around it
        b = bbox_around(lat, lon, 600)
    return label, b


def fetch_overpass(b) -> list[dict]:
    data = urllib.parse.urlencode({"data": overpass_query(b)}).encode()
    last = None
    for url in OVERPASS_URLS:
        for attempt in range(3):
            try:
                return _get_json(url, data)["elements"]
            except Exception as e:     # busy server: wait and retry, then try the mirror
                last = e
                print(f"  Overpass {url} failed ({e}); retrying...", flush=True)
                time.sleep(5 * (attempt + 1))
    raise SystemExit(f"Could not download from Overpass: {last}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("area", nargs="?", help='place name, or bbox "south,west,north,east"')
    ap.add_argument("--name", help="folder name for this area (default: from the place name)")
    ap.add_argument("--radius", type=float, help="metres around the place instead of its own outline")
    ap.add_argument("--list", action="store_true", help="list downloaded areas")
    ap.add_argument("--force", action="store_true", help=f"allow areas larger than {MAX_AREA_KM2:.0f} km2")
    a = ap.parse_args()
    if a.list or not a.area:
        areas = list_areas()
        if not areas:
            print("No maps yet. Example: python scripts/download_area.py \"University of Lagos, Akoka\"")
        for m in areas:
            print(f"{m['slug']:30} {m['name'][:50]:50} {m['places']:5} places  {m['edges']:6} path segments  "
                  f"({m['created']})")
        return
    b = parse_bbox(a.area)
    if b is None:
        print(f"Looking up {a.area!r} ...", flush=True)
        label, b = geocode(a.area, a.radius)
        print(f"  found: {label}")
        name = a.name or a.area
    else:
        name = a.name or f"bbox {a.area}"
    km2 = bbox_area_km2(b)
    print(f"  area: {km2:.2f} km2  bbox (S,W,N,E) = {', '.join(f'{x:.5f}' for x in b)}")
    if km2 > MAX_AREA_KM2 and not a.force:
        raise SystemExit(f"That is {km2:.0f} km2; pick something smaller, use --radius 1000, or --force.")
    print("Downloading walking paths and places from Overpass (this can take a minute) ...", flush=True)
    elements = fetch_overpass(b)
    d = save_area(name, elements, b)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    print(f"Saved {d}: {meta['nodes']} path points, {meta['edges']} segments, {meta['places']} places.")
    if meta["places"] == 0 or meta["edges"] == 0:
        print("Warning: this area has no paths or no named places in OpenStreetMap.", file=sys.stderr)


if __name__ == "__main__":
    main()
