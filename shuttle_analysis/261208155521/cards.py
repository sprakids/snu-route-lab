"""Prepare anonymous farecard flows for the Thursday engineering-stop pilot."""

import argparse
import csv
import gzip
import hashlib
import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ARCHIVES = ROOT / "tdata_campus_cards_2026-11-10" / "archives"
INDEX = "https://t-data.seoul.go.kr/dataprovide/trafficdataviewfile.do?data_id=20006"
TRAIN = ("20261105", "20261112", "20261119")
TEST = ("20261126", "20261203")
TARGET, NEIGHBOR = "120000173", "120000174"
START, END = 19 * 3600, 20 * 3600
SOURCE_NAMES = {
    "20261105": "TAIMS_20261109.zip",
    "20261112": "TAIMS_20261116_20261112.zip",
    "20261119": "TAIMS_20261123_20261119.zip",
    "20261126": "TAIMS_20261130_20261126.zip",
    "20261203": "TAIMS_20261207_20261203.zip",
}
COMMON = ROOT / "261127183058/runs/V13/peak-thu/common.json.gz"


def fetch(day):
    path = ARCHIVES / SOURCE_NAMES[day]
    if path.is_file():
        return path
    with urlopen(INDEX, timeout=45) as response:
        catalog = {
            name: ident
            for ident, name in re.findall(
                r'<option\s+value="(\d+)">\s*(TAIMS_[\d_]+\.zip)\s*</option>',
                response.read().decode("utf8"),
            )
        }
    url = "https://t-data.seoul.go.kr/dataprovide/download.do?id=" + catalog[path.name]
    ARCHIVES.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=ARCHIVES, suffix=".part", delete=False) as tmp:
        partial = Path(tmp.name)
        try:
            with urlopen(
                Request(url, headers={"Referer": INDEX}), timeout=180
            ) as remote:
                while block := remote.read(2**20):
                    tmp.write(block)
                if (
                    remote.headers.get("Content-Length")
                    and int(remote.headers["Content-Length"]) != tmp.tell()
                ):
                    raise OSError("incomplete download")
            tmp.close()
            with ZipFile(partial) as archive:
                archive.getinfo("VW_KSCC_DX_CARD.csv")
            os.replace(partial, path)
        finally:
            tmp.close()
            partial.unlink(missing_ok=True)
    return path


def seconds(stamp, day):
    if len(stamp) != 14 or not stamp.isdigit() or stamp[:8] == "00000000":
        return -1
    offset = (date.fromisoformat(stamp[:8]) - date.fromisoformat(day)).days
    return (
        offset * 86400
        + int(stamp[8:10]) * 3600
        + int(stamp[10:12]) * 60
        + int(stamp[12:])
    )


def prepare(day):
    path = fetch(day)
    out = HERE / "inputs"
    out.mkdir(exist_ok=True)
    with gzip.open(COMMON, "rt", encoding="utf8") as f:
        routes = json.load(f)["city_route_stops"]
    # Observed downstream guard uses the same paid lines and physical off-stops as the simulation.
    downstream = set()
    adjacent = {}
    for rid, stops in routes.items():
        ids = [s["id"] for s in stops]
        if TARGET in ids:
            index = ids.index(TARGET)
            downstream.update((rid, s) for s in ids[index + 1 :])
            if ids.count(TARGET) == 1 and index and index + 1 < len(ids):
                adjacent[rid] = (ids[index - 1], ids[index + 1])
    matched_routes = {r for r, _ in downstream}
    fast = re.compile(
        b"|".join(s.encode() for s in sorted(matched_routes | {TARGET, NEIGHBOR}))
    )
    trips, downstream_actual, vehicles = Counter(), Counter(), {}
    tables = {}
    near = Counter()
    taps = defaultdict(Counter)
    with ZipFile(path) as archive:
        for table in ("DC", "DD", "DX"):
            with archive.open(f"VW_KSCC_{table}_CARD.csv") as f:
                h = next(csv.reader([f.readline().decode("utf-8-sig")]))
                fields = (
                    "STDR_DE",
                    "RIDE_DTM",
                    "ROUTE_ID",
                    "VHCL_ID",
                    "RIDE_BSST_ID",
                    "ALGH_DTM",
                    "ALGH_BSST_ID",
                    "PSNG_NUM",
                )
                indices = [h.index(k) for k in fields]
                seen = 0
                for line in f:
                    if not fast.search(line):
                        continue
                    row = next(csv.reader([line.decode("utf8")]))
                    std, board, rid, vehicle, origin, alight, dest, n = [
                        row[i] for i in indices
                    ]
                    if std != day or not board.startswith(day) or not rid:
                        continue
                    passengers = int(n)
                    if passengers < 0:
                        raise ValueError("negative party size")
                    if rid in matched_routes:
                        sides = adjacent.get(rid, (None, None))
                        for stop, stamp, target_role in (
                            (origin, board, "on"),
                            (dest, alight, "off"),
                        ):
                            if (
                                not stamp.startswith(day)
                                or not "1845" <= stamp[8:12] < "2015"
                            ):
                                continue
                            role = (
                                target_role
                                if stop == TARGET
                                else (
                                    "up"
                                    if stop == sides[0]
                                    else "down"
                                    if stop == sides[1]
                                    else None
                                )
                            )
                            if role and passengers and vehicle.strip("0 "):
                                key = (rid, vehicle)
                                code = vehicles.setdefault(key, len(vehicles) + 1)
                                taps[rid, code][seconds(stamp, day), role] += passengers
                    if (
                        (rid, dest) in downstream
                        and alight.startswith(day)
                        and "19" <= alight[8:10] < "22"
                    ):
                        downstream_actual[rid, dest, int(alight[8:10])] += passengers
                    if (
                        origin not in (TARGET, NEIGHBOR)
                        or board[8:10] != "19"
                        or not passengers
                    ):
                        continue
                    if origin == NEIGHBOR:
                        near[rid] += passengers
                        continue
                    first = seconds(board, day)
                    last = seconds(alight, day)
                    # Retain every boarding, even when the alighting tag is incomplete.
                    if last < first:
                        last = -1
                    key = (rid, vehicle)
                    vehicle_code = (
                        vehicles.setdefault(key, len(vehicles) + 1)
                        if vehicle.strip("0 ")
                        else 0
                    )
                    trips[rid, vehicle_code, first, dest or "unknown", last] += (
                        passengers
                    )
                    seen += passengers
                tables[table] = seen
    if not trips or not near:
        raise ValueError(
            f"No pilot-stop or neighbor traffic for {day}; verify the date and coverage"
        )
    value = {
        "day": day,
        "archive": path.name,
        "source": INDEX,
        "target": TARGET,
        "member_target_boardings": tables,
        "neighbor_by_route": dict(sorted(near.items())),
        "trips": [[*k, n] for k, n in sorted(trips.items())],
        "downstream": [[*k, n] for k, n in sorted(downstream_actual.items())],
        "passage_tags": [
            [rid, vehicle, [[t, role, n] for (t, role), n in sorted(counts.items())]]
            for (rid, vehicle), counts in sorted(taps.items())
        ],
    }
    with path.open("rb") as f:
        value["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
    with tempfile.NamedTemporaryFile(dir=out, delete=False) as tmp:
        tmp.write(json.dumps(value, separators=(",", ":")).encode())
    os.replace(tmp.name, out / f"{day}.json")
    print(f"{day}: {sum(trips.values())} target boardings", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("days", nargs="*", metavar="YYYYMMDD")
    args = parser.parse_args()
    if set(args.days) - set(TRAIN + TEST):
        parser.error("Unknown extract date")
    with ProcessPoolExecutor(max_workers=3) as workers:
        list(workers.map(prepare, args.days or TRAIN + TEST))
