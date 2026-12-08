"""Extract anonymous counts for testing the engineering-stop R without retaining new raw archives."""

import argparse
import csv
import hashlib
import json
import re
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent / "261208155521"
sys.path.insert(0, str(PARENT))
from cards import ARCHIVES, INDEX, NEIGHBOR, SOURCE_NAMES, TARGET
from model import network

EXTRA = ("20260910", "20260917", "20261008", "20261015", "20261022", "20261029")
DAYS = EXTRA + tuple(SOURCE_NAMES) + ("20260903", "20261001", "20260528", "20260604")


def compress_counts(counts):
    return [[*key, value] for key, value in sorted(counts.items())]


def extract(path, day, name):
    stop = TARGET.encode()
    downstream = {
        (route.encode(), dest["id"].encode())
        for route, stops in network()["city_route_stops"].items()
        for i, station in enumerate(stops)
        if station["id"] == TARGET
        for dest in stops[i + 1 :]
    }
    codes = {r for r, _ in downstream} | {stop, NEIGHBOR.encode()}
    pattern = re.compile(b"|".join(b"," + code + b"," for code in sorted(codes)))
    trips, totals, off = Counter(), Counter(), Counter()
    with ZipFile(path) as archive:
        for table in ("DX", "DD", "DC"):
            with archive.open(f"VW_KSCC_{table}_CARD.csv") as src:
                fields = next(csv.reader([src.readline().decode("utf-8-sig")]))
                indices = [
                    fields.index(x)
                    for x in (
                        "STDR_DE",
                        "RIDE_DTM",
                        "ALGH_DTM",
                        "RIDE_BSST_ID",
                        "ALGH_BSST_ID",
                        "ROUTE_ID",
                        "PSNG_NUM",
                    )
                ]
                while chunk := src.read(4 * 1024 * 1024):
                    chunk += src.readline()
                    cursor = 0
                    for match in pattern.finditer(chunk):
                        if match.start() < cursor:
                            continue
                        start = max(
                            cursor, chunk.rfind(b"\n", cursor, match.start()) + 1
                        )
                        end = chunk.find(b"\n", match.end())
                        if end < 0:
                            end = len(chunk)
                        cursor = end + 1
                        row = chunk[start:end].strip().split(b",")
                        if len(row) != len(fields):
                            row = [
                                s.encode()
                                for s in next(
                                    csv.reader([chunk[start:end].decode("utf8")])
                                )
                            ]
                        std, board, alight, origin, dest, route, mass = (
                            row[i] for i in indices
                        )
                        if std != day.encode() or board[:8] != std or not route:
                            continue
                        n = int(mass)
                        if n < 0:
                            raise ValueError("Negative card count")
                        hour = int(board[8:10])
                        off_hour = (
                            int(alight[8:10])
                            if alight[:8] == std and alight >= board
                            else -1
                        )
                        if (route, dest) in downstream and 19 <= off_hour < 22:
                            off[route.decode(), dest.decode(), off_hour] += n
                        if (
                            origin not in (stop, NEIGHBOR.encode())
                            or not 18 <= hour <= 20
                            or not n
                        ):
                            continue
                        totals[origin.decode(), hour] += n
                        if origin == stop and hour == 19:
                            trips[
                                route.decode(),
                                int(board[10:12]) // 15,
                                dest.decode() or "unknown",
                                off_hour,
                            ] += n
    if not trips or sum(trips.values()) != totals[TARGET, 19]:
        raise ValueError(f"Invalid input for {day}")
    with path.open("rb") as raw:
        digest = hashlib.file_digest(raw, "sha256").hexdigest()
    result = {
        "day": day,
        "source": name,
        "sha256": digest,
        "totals": compress_counts(totals),
        "trips": compress_counts(trips),
        "downstream": compress_counts(off),
    }
    dest = HERE / "inputs" / f"{day}.json"
    with tempfile.NamedTemporaryFile(
        mode="w", dir=dest.parent, encoding="utf8", delete=False
    ) as tmp:
        json.dump(result, tmp, separators=(",", ":"))
    Path(tmp.name).replace(dest)
    print(f"Prepared {day}", flush=True)


def prepare(day, catalog):
    dest = HERE / "inputs" / f"{day}.json"
    if dest.exists():
        return
    public = (date.fromisoformat(day) + timedelta(days=4)).strftime("%Y%m%d")
    name = SOURCE_NAMES.get(day, f"TAIMS_{public}_{day}.zip")
    local = ARCHIVES / name
    if local.is_file():
        extract(local, day, name)
        return
    with tempfile.TemporaryDirectory(prefix="snu-r-") as folder:
        path = Path(folder) / name
        req = Request(
            f"https://t-data.seoul.go.kr/dataprovide/download.do?id={catalog[name]}",
            headers={"Referer": INDEX},
        )
        with urlopen(req, timeout=180) as remote, path.open("wb") as f:
            while block := remote.read(1024 * 1024):
                f.write(block)
            if remote.headers.get("Content-Length") and f.tell() != int(
                remote.headers["Content-Length"]
            ):
                raise ValueError("Incomplete download")
        extract(path, day, name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("days", nargs="*", help="Thursday service dates, YYYYMMDD")
    args = parser.parse_args()
    days = tuple(args.days) or DAYS
    if any(
        date.fromisoformat(d).strftime("%Y%m%d") != d
        or date.fromisoformat(d).weekday() != 3
        for d in days
    ):
        parser.error("Use Thursday service dates in YYYYMMDD format")
    with urlopen(INDEX, timeout=45) as src:
        catalog = {
            name: ident
            for ident, name in re.findall(
                r'<option\s+value="(\d+)">\s*(TAIMS_[\d_]+\.zip)\s*</option>',
                src.read().decode("utf8"),
            )
        }
    (HERE / "inputs").mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda d: prepare(d, catalog), days))
