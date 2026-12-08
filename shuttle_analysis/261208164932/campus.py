"""Discover served campus stops in the Seoul farecard route master, then match directed sections."""
import csv
import hashlib
import io
import json
from collections import defaultdict
from functools import cache
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MASTER = ROOT / "tdata_campus_cards_2026-11-10/archives/TAIMS_20261207_20261203.zip"
BOUNDARY = ROOT / "261124103744/campus-survey/seoul-school-boundary.geojson"
GATE = {"120000028", "120000029", "120000670"}
GATE_ROUTES = {"100100252", "100100263", "100100521"}  # Existing planner alternatives at the main gate.


def inside(x, y, ring):
    return sum((b > y) != (d > y) and x < (c-a)*(y-b)/(d-b)+a
               for (a,b),(c,d) in zip(ring, ring[1:])) % 2 == 1


def degrees(field):
    value = float(field)
    return int(value // 100) + (value % 100) / 60


def registry():
    boundary = json.loads(BOUNDARY.read_bytes())["geometry"]
    assert boundary["type"] == "Polygon"
    outline, *holes = boundary["coordinates"]
    xmin, xmax = min(x for x,y in outline), max(x for x,y in outline)
    ymin, ymax = min(y for x,y in outline), max(y for x,y in outline)
    by_route = defaultdict(dict)
    conflicts = set()
    metadata = {}
    with ZipFile(MASTER) as archive:
        raw = archive.read("VW_KSCC_DH_CARD.csv")
        rdr = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        for r in rdr:
            if r["SIDO_NM"] != "서울특별시" or r["COMBINE_TYPE"] not in ("시내", "마을"):
                continue
            x, y = r["BSST_LAT"], r["BSST_LON"]  # The file puts longitude DDMM in BSST_LAT.
            interior = False
            if x and y:
                x, y = degrees(x), degrees(y)
                interior = xmin <= x <= xmax and ymin <= y <= ymax and inside(x,y,outline) and not any(inside(x,y,h) for h in holes)
            rid, seq = r["ROUTE_ID"], int(r["BSST_ORDER"])
            stop = (r["BSST_ID"], r["BSST_NM"], interior)
            if seq in by_route[rid] and by_route[rid][seq] != stop:
                conflicts.add(rid)
            by_route[rid][seq] = stop
            metadata[rid] = (r["ROUTE_NM"], r["COMBINE_TYPE"])
    sections = []
    for rid, stops in sorted(by_route.items()):
        enters = any(inside_school for _,_,inside_school in stops.values())
        if not enters and rid not in GATE_ROUTES:
            continue
        if rid in conflicts:
            raise ValueError(f"Ambiguous sequence in selected route {rid}")
        for seq, (origin, start, a) in sorted(stops.items()):
            if seq+1 not in stops:
                continue
            dest, end, b = stops[seq+1]
            if a and b:
                scope = "campus"
            elif a or b:
                scope = "exit" if a else "entry"
            elif origin in GATE or dest in GATE:
                scope = "gate"
            else:
                continue
            sections.append(dict(route=rid, name=metadata[rid][0], kind=metadata[rid][1], sequence=seq,
                                 origin=origin, dest=dest, start=start, end=end, scope=scope))
    return dict(master_date="20261203", master_sha256=hashlib.sha256(raw).hexdigest(),
                boundary_sha256=hashlib.sha256(BOUNDARY.read_bytes()).hexdigest(), sections=sections)


@cache
def sections():
    data = json.loads((HERE / "registry.json").read_bytes())
    return {(r["route"],r["sequence"]): r for r in data["sections"]}


@cache
def _by_pair():
    data = defaultdict(list)
    for edge in sections().values():
        data[edge["route"], edge["origin"], edge["dest"]].append(edge)
    return data


def match_edge(route, sequence, origin, dest):
    exact = sections().get((route, sequence))
    if exact and (exact["origin"],exact["dest"]) == (origin,dest):
        return exact
    candidates = _by_pair().get((route,origin,dest), [])
    return candidates[0] if len(candidates) == 1 else None


if __name__ == "__main__":
    (HERE / "registry.json").write_text(json.dumps(registry(), ensure_ascii=False, indent=1), encoding="utf8")
