"""Build the small bundled sample map (maps/sample/) used by DEMO_MODE and the tests.

It is a FICTIONAL campus ("Wayfarer Sample Campus"), written as Overpass-API JSON
and converted with the same code as real downloads (scripts/download_area.py),
so the demo exercises the real conversion path.

    python scripts/make_sample_map.py
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from download_area import MAPS_DIR, save_area  # noqa: E402

ORIGIN = (6.5158, 3.3898)     # illustrative coordinates from SPEC.md
DEMO_START = (-255.0, -8.0)   # metres east, north of ORIGIN: the bus stop


def ll(x: float, y: float) -> tuple[float, float]:
    """Metres east/north of ORIGIN -> (lat, lon)."""
    lat = ORIGIN[0] + y / 111320.0
    lon = ORIGIN[1] + x / (111320.0 * math.cos(math.radians(ORIGIN[0])))
    return round(lat, 7), round(lon, 7)


def sample_elements() -> list[dict]:
    els: list[dict] = []
    nid = [1000]
    at: dict[tuple[float, float], int] = {}

    def node(x, y, tags=None):
        if (x, y) in at and not tags:
            return at[(x, y)]
        if (x, y) in at:
            n = next(e for e in els if e.get("id") == at[(x, y)])
            n.setdefault("tags", {}).update(tags)
            return at[(x, y)]
        nid[0] += 1
        lat, lon = ll(x, y)
        e = {"type": "node", "id": nid[0], "lat": lat, "lon": lon}
        if tags:
            e["tags"] = tags
        els.append(e)
        at[(x, y)] = nid[0]
        return nid[0]

    wid = [5000]

    def way(points, tags):
        wid[0] += 1
        els.append({"type": "way", "id": wid[0], "nodes": [node(x, y) for x, y in points], "tags": tags})

    def line(x0, y0, x1, y1, step=50):
        n = max(1, int(round(math.hypot(x1 - x0, y1 - y0) / step)))
        return [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n + 1)]

    # Crossing where Library Walk crosses Main Road.
    node(0, 0, {"highway": "crossing", "crossing": "uncontrolled"})
    way(line(-300, 0, 300, 0), {"highway": "tertiary", "name": "Main Road", "name:fr": "Route principale"})
    way(line(0, -60, 0, 0, 30), {"highway": "footway", "footway": "crossing", "name": "Library Walk"})
    way(line(0, 0, 0, 300), {"highway": "footway", "name": "Library Walk", "name:fr": "Allée de la bibliothèque"})
    way(line(0, 300, 250, 300), {"highway": "residential", "name": "Senate Lane"})
    way(line(250, 300, 250, 330, 30), {"highway": "service"})            # to the Engineering door
    way(line(200, 0, 200, -100), {"highway": "footway", "name": "Lagoon Path"})
    way([(200, -100), (200, -120)], {"highway": "steps", "name": "Lagoon Path"})
    way(line(200, -120, 200, -250) + line(200, -250, 0, -250)[1:], {"highway": "footway", "name": "Lagoon Path"})
    way(line(0, -250, 0, -60), {"highway": "footway", "name": "Library Walk"})
    way(line(-300, 0, -300, 200), {"highway": "residential", "name": "Gate Road"})
    way(line(-300, 200, 0, 200), {"highway": "footway", "name": "Senate Walk"})
    way(line(-150, 0, -150, 15, 15), {"highway": "footway"})               # to the bookshop
    way([(-260, -8), (-250, -8), (-250, 0)], {"highway": "footway"})       # bus stop to the road

    def place(x, y, tags, kind="node"):
        if kind == "node":
            nid[0] += 1
            lat, lon = ll(x, y)
            els.append({"type": "node", "id": nid[0], "lat": lat, "lon": lon, "tags": tags})
        else:
            wid[0] += 1
            lat, lon = ll(x, y)
            els.append({"type": "way", "id": wid[0], "center": {"lat": lat, "lon": lon}, "tags": tags})

    place(-258, -10, {"highway": "bus_stop", "name": "Campus Gate Bus Stop", "name:fr": "Arrêt Porte du Campus"})
    place(250, 345, {"building": "university", "name": "Faculty of Engineering", "name:fr": "Faculté d'ingénierie",
                     "name:ar": "كلية الهندسة", "ref": "FE"}, "way")
    place(250, 330, {"entrance": "main", "door": "hinged"})
    place(320, 345, {"building": "yes", "name": "Engineering Annex", "name:fr": "Annexe d'ingénierie"}, "way")
    place(60, 200, {"building": "library", "amenity": "library", "name": "Main Library",
                    "name:fr": "Bibliothèque principale", "name:ar": "المكتبة الرئيسية", "name:yo": "Ilé-ìkàwé Àgbà"},
          "way")
    place(10, 200, {"entrance": "main"})
    place(-60, 250, {"building": "yes", "name": "Senate Building", "name:fr": "Bâtiment du Sénat"}, "way")
    place(-150, 20, {"shop": "books", "name": "Campus Bookshop", "name:fr": "Librairie du campus"})
    place(205, -255, {"amenity": "cafe", "name": "Lagoon Café", "name:fr": "Café de la lagune"})
    place(-300, 205, {"barrier": "gate", "name": "North Gate", "name:fr": "Porte nord"})
    place(-120, -40, {"amenity": "bench"})       # unnamed: not a destination
    return els


def build(out_dir: Path = MAPS_DIR) -> Path:
    s, w = ll(-400, -350)
    n, e = ll(450, 450)
    d = save_area("Wayfarer Sample Campus (fictional)", sample_elements(), (s, w, n, e), out_dir, source="sample")
    # Rename the folder to "sample" and record where the demo walk starts.
    import json
    import shutil
    target = out_dir / "sample"
    if d != target:
        if target.exists():
            shutil.rmtree(target)
        d.rename(target)
    meta = json.loads((target / "meta.json").read_text(encoding="utf-8"))
    meta["slug"] = "sample"
    meta["demo_start"] = list(ll(*DEMO_START))
    meta["fictional"] = True
    meta["attribution"] = "Fictional sample data made for Wayfarer AI (not a real place)"
    (target / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return target


if __name__ == "__main__":
    p = build()
    print(f"Wrote {p}")
