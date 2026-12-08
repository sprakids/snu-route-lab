"""R261208155521. Fare-paid boarding/alighting leg model for a local high-error stratum."""

import argparse
import csv
import gzip
import json
import random
from bisect import bisect_left
from collections import Counter
from dataclasses import astuple, dataclass
from datetime import date
from functools import lru_cache
from math import isclose
from pathlib import Path

from cards import COMMON, END, HERE, ROOT, SOURCE_NAMES, START, TARGET, TRAIN

VERSION = "R261208155521"
BASE = "R261127183058"
RELEASE = "V12"
GROUPS = {"120900119": "nak", "120900110": "nak", "120000150": "snu"}


@dataclass(frozen=True, slots=True)
class Ride:
    route: str
    vehicle: str
    origin: str
    board_sec: float
    dest: str
    alight_sec: float
    passengers: float
    source: str


def book(path):
    with gzip.open(path, "rt", encoding="utf8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def network():
    return book(COMMON)


@lru_cache(maxsize=4)
def baseline(name, service, weekday):
    case = f"{service}-{weekday}"
    if name == BASE:
        folder = ROOT / "261127183058/runs/V13" / case
    elif name == RELEASE:
        folder = ROOT / "261125170855/runs/candidate" / case
    else:
        raise ValueError(name)
    audit = book(folder / f"audit-{case}.json.gz")
    net = network()
    routes = net["city_route_stops"]
    events = {
        (veh, node, t): (rid, i, board)
        for t, node, veh, _, _, _, board, _, _, _, _, rid, i in audit["events"]
        if rid in routes
    }
    rides = Counter()
    accounted = Counter()
    for trip in audit["legs"]:
        for mode, t, end, _, node, _, veh, *_rest in trip["legs"]:
            key = (veh, node, t)
            if mode != 3 or key not in events:
                continue
            rid, i, _ = events[key]
            offsets = net["route_info"][rid]["offsets"]
            j = bisect_left(offsets, offsets[i] + end - t - 1e-5, i + 1)
            if j == len(offsets) or not isclose(
                offsets[j] - offsets[i], end - t, abs_tol=1e-5
            ):
                raise ValueError(f"Unresolved alighting position: {key}")
            stops = routes[rid]
            w = trip["weight"]
            accounted[key] += w
            rides[rid, f"sim-{veh}", stops[i]["id"], t, stops[j]["id"], end] += w
    if any(not isclose(accounted[k], v[2], abs_tol=1e-6) for k, v in events.items()):
        raise ValueError("Paid boardings disagree with frozen vehicle events")
    return tuple(Ride(*k, w, name) for k, w in rides.items())


def at_target(ride):
    return ride.origin == TARGET and START <= ride.board_sec < END


@lru_cache(maxsize=10)
def observed(day):
    path = HERE / "inputs" / f"{day}.json"
    data = json.loads(path.read_bytes())
    if data["day"] != day or data["target"] != TARGET:
        raise ValueError("Card input day/stop mismatch")
    rides = tuple(
        Ride(
            route,
            f"card-{day}-{vehicle}" if vehicle else "",
            TARGET,
            board,
            dest,
            alight,
            mass,
            day,
        )
        for route, vehicle, board, dest, alight, mass in data["trips"]
    )
    if any(not at_target(r) or r.passengers <= 0 for r in rides):
        raise ValueError("Invalid target cohort")
    if sum(r.passengers for r in rides) != sum(
        data["member_target_boardings"].values()
    ):
        raise ValueError("Card passenger totals disagree")
    return rides, data


def qualifies(dates, base_target):
    """Pilot rule: same-signed miss >=30 boardings and >=25% on at least 2/3 of days (min. 2)."""
    signs = Counter()
    for day in dates:
        measured = sum(r.passengers for r in observed(day)[0])
        difference = measured - base_target
        if abs(difference) >= 30 and abs(difference) >= 0.25 * max(1, measured):
            signs[difference > 0] += 1
    return bool(signs and max(signs.values()) >= max(2, (2 * len(dates) + 2) // 3))


def replace_cohort(base, replacement):
    """Remove BOTH ends of every old paid leg before adding its observed counterpart."""
    return tuple(r for r in base if not at_target(r)) + tuple(replacement)


def run(day, mode, service="peak", donor=None, seed=0):
    dt = date.fromisoformat(day)
    if dt.weekday() >= 5:
        raise ValueError("Frozen comparison runs are available for Mon–Fri only")
    weekday = ("mon", "tue", "wed", "thu", "fri")[dt.weekday()]
    base = baseline(BASE, service, weekday)
    if weekday != "thu":
        if donor:
            raise ValueError("The pilot covers Thursdays only")
        return base, "baseline_outside_pilot"
    if mode == "replay":
        if donor:
            raise ValueError("Replay always uses the requested day's observed records")
        training = TRAIN
        source = day
    elif mode == "forecast":
        # A donor is a whole prior Thursday. All other dates, including the scoring day, are excluded.
        training = tuple(d for d in TRAIN if d < day and SOURCE_NAMES[d][6:14] < day)
        if donor and donor not in training:
            raise ValueError("Forecast donor must be an earlier training Thursday")
        source = donor or (random.Random(seed).choice(training) if training else None)
    else:
        raise ValueError(mode)
    base_count = sum(r.passengers for r in base if at_target(r))
    if not qualifies(training, base_count):
        return base, "baseline_below_evidence_threshold"
    return replace_cohort(base, observed(source)[0]), source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("forecast", "replay"))
    parser.add_argument("day", help="YYYYMMDD")
    parser.add_argument("--service", choices=("peak", "regular"), default="peak")
    parser.add_argument("--donor", choices=TRAIN)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="whole-network paid ride ledger (.csv or .csv.gz)",
    )
    parser.add_argument(
        "--queue-output",
        type=Path,
        help="pilot event log (default: next to the paid ride ledger)",
    )
    args = parser.parse_args()
    day = date.fromisoformat(args.day).strftime("%Y%m%d")
    rides, source = run(day, args.mode, args.service, args.donor, args.seed)
    queue_path = args.queue_output
    if source.isdigit() and queue_path is None:
        queue_path = args.output.with_name(args.output.name + ".queue.csv")
    if queue_path:
        if args.output.resolve() == queue_path.resolve():
            parser.error("Ride and queue output paths must differ")
        if not source.isdigit():
            parser.error(
                "No eligible Thursday observation template for a queue reconstruction"
            )
        from queue_inference import queue_run, write_log

        queue_rows, _, _ = queue_run(source, args.service)
        write_log(
            queue_path,
            [dict(day=day, mode=args.mode, template=source, **r) for r in queue_rows],
        )
    opener = gzip.open if args.output.suffix == ".gz" else open
    with opener(args.output, "wt", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(
            (
                "model",
                "day",
                "mode",
                "route",
                "vehicle",
                "origin",
                "board_sec",
                "dest",
                "alight_sec",
                "passengers",
                "source",
            )
        )
        for ride in sorted(
            rides, key=lambda r: (r.board_sec, r.route, r.origin, r.vehicle, r.dest)
        ):
            writer.writerow((VERSION, day, args.mode, *astuple(ride)))
    print(
        json.dumps(
            {
                "model": VERSION,
                "day": day,
                "mode": args.mode,
                "source": source,
                "target_boardings": sum(r.passengers for r in rides if at_target(r)),
                "output": str(args.output),
                "queue_output": str(queue_path) if queue_path else None,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
