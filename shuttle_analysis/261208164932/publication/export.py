"""Publish aggregate V13 forecasts for the reference teaching week."""
import csv
import gzip
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from model import ROOT, VERSION, WEEK, match_edge, predict, sections

RELEASE = "V261208164932"
REPLAY = "V261125170855"
SITE = ROOT / "simulation_viewer_2026-11-07/deployment" / f"map_{REPLAY}"
PUBLIC = SITE / "public"
OUT = PUBLIC / RELEASE
MONDAY = date(2026, 12, 7)


def dump(name, data):
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, allow_nan=False,
                                       separators=(",", ":")), encoding="utf8")


def export_pilot(service, day, case):
    script = str(ROOT / "261208161501/forecast.py")
    path = OUT / f"{case}-engineering.csv"
    subprocess.run([sys.executable, script, "point", day, "--service", service, "--output", str(path)], check=True)
    with path.open(encoding="utf-8-sig") as f:
        estimate = next(float(r["estimate"]) for r in csv.DictReader(f) if r["metric"] == "total")
    # Only aggregate stop events are public. Keep the donor scenarios separate.
    fields = ["source_day", "route", "second", "queue_before", "board", "queue_left", "possible_capacity_residual"]
    with TemporaryDirectory() as tmp, (OUT / f"{case}-queues.csv").open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        rides, queue = Path(tmp) / "rides.csv", Path(tmp) / "queue.csv"
        for donor in ("20261105", "20261112", "20261119"):
            subprocess.run([sys.executable, script, "forecast", day, "--donor", donor, "--service", service,
                            "--output", str(rides), "--queue-output", str(queue)], check=True, stdout=subprocess.DEVNULL)
            with queue.open(encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    if abs(float(row["queue_before"]) - float(row["board"]) - float(row["queue_left"])) > 1e-6:
                        raise ValueError("Pilot FIFO mass is inconsistent")
                    writer.writerow(dict(source_day=donor, **{k: row[k] for k in fields[1:]}))
    return dict(stop="120000173", hour=19, boardings=estimate)


def main():
    OUT.mkdir(exist_ok=True)
    edges = list(sections().values())
    with gzip.open(PUBLIC / REPLAY / "viewer-data/common.json.gz", "rt", encoding="utf8") as f:
        common = json.load(f)
    assert common["candidate_id"] == REPLAY
    indices = {(e["route"], e["sequence"]): i for i, e in enumerate(edges)}
    path_map = {}
    for rid, stops in common["city_route_stops"].items():
        paths = common["route_info"][rid]["segments"]
        assert len(paths) == len(stops) - 1
        for a, b, path in zip(stops[:-1], stops[1:], paths, strict=True):
            e = match_edge(rid, a["seq"], a["id"], b["id"])
            if e:
                key = f"{rid}/{path}"
                idx = indices[rid, e["sequence"]]
                assert path_map.setdefault(key, idx) == idx
    names = {r["route_id"]: r["name"] for r in common["city_services"]}
    assert len(edges) == 143 and len({e["route"] for e in edges}) == 8
    catalog = dict(release=RELEASE, family="V13", source=VERSION, replay=REPLAY,
                   reference_week=str(MONDAY), unit="passengers_per_passage",
                   routes=names, edges=edges, paths=path_map, cases={})
    for i, weekday in enumerate(WEEK):
        day = (MONDAY + timedelta(days=i)).strftime("%Y%m%d")
        for service in ("peak", "regular"):
            case = f"{service}-{weekday}"
            rows = predict(day, service)
            def hourly_values(edge):
                out = []
                for h in range(24):
                    row = rows[edge["route"], edge["sequence"], h]
                    assert not row["last_input_release"] or row["last_input_release"] < day
                    value = row["estimated_per_pass"]
                    out.append(round(value, 3) if value is not None else None)
                return out
            matrix = [hourly_values(e) for e in edges]
            catalog["cases"][case] = day
            dump(case + ".json", dict(release=RELEASE, case=case, date=day, loads=matrix))
            if weekday == "thu":
                catalog.setdefault("engineering", {})[case] = export_pilot(service, day, case)
    dump("release.json", catalog)
    print(f"{RELEASE}: {len(edges)} directed sections, {len(path_map)} matched route/path pairs, 10 cases")


if __name__ == "__main__":
    main()
