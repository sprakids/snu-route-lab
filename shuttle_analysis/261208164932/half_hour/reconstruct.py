"""Reconstruct minute-tagged stop visits. No card, passenger or vehicle IDs are exported."""
import csv
import io
import json
import re
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from functools import cache
from zipfile import ZipFile

from fetch_cards import DAYS, HERE, RAW, SOURCE_DAYS

sys.path.insert(0, str(HERE.parent))
from campus import match_edge, sections

BASE = date.fromisoformat(DAYS[0])


@cache
def day_offset(day):
    return (date.fromisoformat(day) - BASE).days * 86400


def seconds(stamp):
    if len(stamp) != 14 or stamp.startswith("0000") or not stamp.isdigit():
        return None
    return day_offset(stamp[:8]) + int(stamp[8:10])*3600 + int(stamp[10:12])*60 + int(stamp[-2:])


def read_source(day):
    route_ids = {route for route, _ in sections()}
    matcher = re.compile(b",(?:" + b"|".join(r.encode() for r in sorted(route_ids)) + b"),")
    archive, = RAW.glob("*_" + day + ".zip")
    orders, runs, qa = defaultdict(dict), defaultdict(list), Counter()
    with ZipFile(archive) as z:
        with z.open("VW_KSCC_DH_CARD.csv") as f:
            for r in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                if r["ROUTE_ID"] in route_ids:
                    seq, stop = int(r["BSST_ORDER"]), r["BSST_ID"]
                    assert orders[r["ROUTE_ID"]].setdefault(seq, stop) == stop
        for name in ("DC", "DD", "DX"):
            with z.open("VW_KSCC_" + name + "_CARD.csv") as f:
                header = next(csv.reader([f.readline().decode("utf-8-sig")]))
                names = "STDR_DE ROUTE_ID VHCL_ID TRIP_DEPR_DTM RIDE_BSST_ID RIDE_DTM ALGH_BSST_ID ALGH_DTM PSNG_NUM"
                indices = [header.index(k) for k in names.split()]
                while block := f.read(4 * 1024 * 1024):
                    block += f.readline()
                    cursor = 0
                    for found in matcher.finditer(block):
                        if found.start() < cursor:
                            continue
                        start = block.rfind(b"\n", cursor, found.start()) + 1
                        end = block.find(b"\n", found.end())
                        end = end if end >= 0 else len(block)
                        line = block[max(start, cursor):end].rstrip(b"\r").decode("utf8")
                        cursor = end + 1
                        fields = line.split(",") if '"' not in line else next(csv.reader([line]))
                        std, rid, vehicle, trip, a, on, b, off, mass = (fields[i] for i in indices)
                        if rid not in route_ids or std != day:
                            continue
                        qa["route_rows"] += 1
                        t, u, n = seconds(on), seconds(off), int(mass or 0)
                        if t is None or n <= 0 or not vehicle.strip("0 ") or not trip.strip("0 "):
                            qa["missing_run_or_entry"] += 1
                            continue
                        if u is not None and u < t:
                            u = None
                            qa["invalid_exit_time"] += 1
                        a, b = a if a.strip("0 ") else "", b if b.strip("0 ") else ""
                        runs[rid, vehicle, trip].append((t, u, a, b, n))
                        qa["known_nonzero_seconds"] += int(t % 60 != 0 or (u or 0) % 60 != 0)
    print(day, len(runs), "card runs", flush=True)
    return orders, runs, qa


def clusters(times):
    # A long gap signals another visit; a long continuous stay is excluded below.
    first = last = None
    for t in sorted(set(times)):
        if last is not None and t - last > 180:
            yield first, last
            first = None
        if first is None:
            first = t
        last = t
    if first is not None:
        yield first, last


def visits(rid, legs, ids, edges, totals, qa):
    tags = defaultdict(list)
    for t, u, a, b, _ in legs:
        if a in ids:
            tags[a].append(t)
        if u is not None and b in ids:
            tags[b].append(u)
    candidates = {a:list(clusters(times)) for a,times in tags.items()}
    # Same-minute neighboring tags have unknown order. Only strictly earlier/later
    # unique anchors may disambiguate a repeated stop ID.
    anchors = sorted((t, ids[a][0]) for a, spans in candidates.items()
                     if len(ids[a]) == 1 and len(spans) == 1 for t in set(spans[0]))
    clock = [t for t,_ in anchors]
    for a, spans in candidates.items():
        opts = ids[a]
        if not any(seq in edges for seq in opts):
            continue
        selected = defaultdict(list)
        for first,last in spans:
            if last < 0 or last >= 5*86400:
                continue
            if last-first > 180 or first//1800 != last//1800:
                qa["long_or_boundary"] += 1
                continue
            if len(opts) == 1:
                if len(spans) != 1:
                    qa["multiple_visits_unique_id"] += 1
                    continue
                seq = opts[0]
            else:
                left, right = bisect_left(clock, first)-1, bisect_right(clock,last)
                if left < 0 or right >= len(clock) or first-clock[left] > 720 or clock[right]-last > 720:
                    qa["unresolved_direction"] += 1
                    continue
                at_left = [s for _,s in anchors[bisect_left(clock,clock[left]):left+1]]
                at_right = [s for _,s in anchors[right:bisect_right(clock,clock[right])]]
                choices = [s for s in opts if max(at_left) < s < min(at_right)]
                if len(choices) != 1:
                    qa["unresolved_direction"] += 1
                    continue
                seq = choices[0]
            if seq in edges:
                selected[seq].append((first,last))
        for seq, pairs in selected.items():
            if len(pairs) != 1:
                qa["duplicate_run_sequence"] += len(pairs)
                continue
            first, last = pairs[0]
            through = boarded = 0
            for t,u,origin,dest,n in legs:
                if u is None or u <= last or not dest or dest == a:
                    continue
                if origin == a and first <= t <= last:
                    boarded += n
                elif origin and origin != a and t < first:
                    through += n
            day_i, second = divmod(last,86400)
            row = totals[DAYS[day_i],rid,edges[seq],second//1800]
            row[0] += 1
            row[1] += through + boarded
            qa["counted_visits"] += 1


def main():
    canonical, merged, qa = None, {}, Counter()
    with ProcessPoolExecutor(max_workers=3) as pool:
        for orders, runs, quality in pool.map(read_source,SOURCE_DAYS):
            if canonical is None:
                canonical = orders
            assert canonical == orders, "Daily stop sequence changed within evaluation"
            for k,legs in runs.items():
                if k in merged:
                    qa["run_keys_crossing_files"] += 1
                    merged[k].extend(legs)
                else:
                    merged[k] = legs
            qa.update(quality)
    ids = defaultdict(lambda:defaultdict(list))
    edges = defaultdict(dict)
    for rid, stops in canonical.items():
        for seq, stop in stops.items():
            ids[rid][stop].append(seq)
            e = match_edge(rid,seq,stop,stops.get(seq+1))
            if e:
                edges[rid][seq] = e["sequence"]
    totals = defaultdict(lambda:[0,0])
    for (rid,_,_), legs in merged.items():
        visits(rid,legs,ids[rid],edges[rid],totals,qa)
    with (HERE/"card_bins.csv").open("w",newline="",encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(("day","route","sequence","slot","tagged_visits","confirmed_load"))
        w.writerows([*k,*v] for k,v in sorted(totals.items()))
    qa["route_sequences_matched"] = sum(map(len,edges.values()))
    assert qa["counted_visits"] == sum(n for n,_ in totals.values())
    (HERE/"quality.json").write_text(json.dumps(qa,indent=2),encoding="utf8")
    print(dict(qa), flush=True)


if __name__ == "__main__":
    main()
