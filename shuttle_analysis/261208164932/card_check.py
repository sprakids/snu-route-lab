"""Reconstruct card-confirmed occupants of tagged departures without retaining identifiers."""
import csv
import hashlib
import json
import re
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from zipfile import ZipFile

from campus import HERE, sections

sys.path.insert(0, str(HERE.parent / "261208155521"))
from cards import ARCHIVES, SOURCE_NAMES, seconds


def extract(day):
    path = ARCHIVES / SOURCE_NAMES[day]
    digest = json.loads((HERE.parent / "261208161501" / "inputs" / (day + ".json")).read_bytes())["sha256"]
    with path.open("rb") as fp:
        if hashlib.file_digest(fp, "sha256").hexdigest() != digest:
            raise ValueError(f"Unexpected source archive for {day}")
    routes = {route for route, _ in sections()}
    origins = {(route, edge["origin"]) for (route,_),edge in sections().items()}
    pattern = re.compile(b",(?:" + b"|".join(r.encode() for r in sorted(routes)) + b"),")
    runs = defaultdict(list)
    names = "STDR_DE ROUTE_ID VHCL_ID TRIP_DEPR_DTM RIDE_BSST_ID RIDE_DTM ALGH_BSST_ID ALGH_DTM PSNG_NUM".split()
    with ZipFile(path) as z:
        with z.open("VW_KSCC_DH_CARD.csv") as f:
            master = csv.DictReader(line.decode("utf-8-sig") for line in f)
            stop_sequences = defaultdict(set)
            for row in master:
                pair = row["ROUTE_ID"], row["BSST_ID"]
                if pair in origins:
                    stop_sequences[pair].add(int(row["BSST_ORDER"]))
        for suffix in ("DC", "DD", "DX"):
            with z.open(f"VW_KSCC_{suffix}_CARD.csv") as f:
                header = next(csv.reader([f.readline().decode("utf-8-sig")]))
                indices = [header.index(n) for n in names]
                while block := f.read(4 * 1024 * 1024):
                    block += f.readline()
                    cursor = 0
                    for match in pattern.finditer(block):
                        if match.start() < cursor:
                            continue
                        start = block.rfind(b"\n", cursor, match.start()) + 1
                        start = max(start, cursor)
                        end = block.find(b"\n", match.end())
                        if end < 0:
                            end = len(block)
                        cursor = end + 1
                        line = block[start:end].rstrip(b"\r")
                        fields = line.decode("utf8").split(",")
                        if len(fields) != len(header) or b'"' in line:
                            fields = next(csv.reader([line.decode("utf8")]))
                        std, route, vehicle, trip, origin, board, dest, alight, mass = (fields[i] for i in indices)
                        if std != day or route not in routes or not vehicle.strip("0 ") or not trip.strip("0 "):
                            continue
                        on, off = seconds(board, day), seconds(alight, day)
                        # A missing exit can establish a boarding, never continued occupancy.
                        if not 0 <= on <= 21 * 3600 or (0 <= off < 18 * 3600):
                            continue
                        if int(mass) > 0:
                            runs[route, vehicle, trip].append((on, off, origin, dest, int(mass)))
    result = []
    for (route, vehicle, trip), legs in runs.items():
        tags = defaultdict(list)
        for on, off, orig, dest, _ in legs:
            for stop, t in ((orig, on), (dest, off)):
                if (route, stop) in origins and t >= 0:
                    tags[stop].append(t)
        for stop, times in tags.items():
            seqs = stop_sequences[route, stop]
            if len(seqs) != 1:
                continue
            seq = next(iter(seqs))
            edge = sections().get((route, seq))
            if not edge or edge["origin"] != stop:
                continue
            first, last = min(times), max(times)
            if first < 18 * 3600 or last >= 21 * 3600 or last - first > 180:
                continue
            through = sum(n for on, off, orig, dest, n in legs if 0 <= on < first and off > last
                          and orig.strip("0 ") and dest.strip("0 ") and stop not in (orig,dest))
            board = sum(n for on, _, orig, _, n in legs if orig == stop and first <= on <= last)
            board_known = sum(n for on, off, orig, dest, n in legs if orig == stop and first <= on <= last
                              and off > last and dest.strip("0 ") and dest != stop)
            result.append(dict(day=day, route=route, sequence=seq, origin=stop, first_tag_s=first, last_tag_s=last,
                               board=board, confirmed_board_still_on=board_known,
                               confirmed_through=through, confirmed_outgoing=through + board_known))
    return sorted(result, key=lambda r: (r["route"], r["last_tag_s"]))


if __name__ == "__main__":
    with ProcessPoolExecutor(max_workers=2) as pool:
        rows = [r for group in pool.map(extract, SOURCE_NAMES) for r in group]
    with (HERE / "card_passages.csv").open("w", encoding="utf-8", newline="") as out:
        w = csv.DictWriter(out, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} tagged runs")
