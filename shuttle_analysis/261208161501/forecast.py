"""Emit the case ledger and its FIFO queue with the same passenger weights."""

import argparse
import csv
import gzip
import json
from collections import defaultdict
from dataclasses import asdict, replace
from datetime import date
from math import isclose
from pathlib import Path

from guarded import (
    VERSION,
    cells,
    dated_supplement,
    downstream_grid,
    mean_cells,
    previous,
    protected_forecast,
    ride_cell,
    with_background,
)
from queue_inference import queue_run


def weighted_queue(source, service, factors, rides):
    rows, _, trips = queue_run(source, service)
    if not factors:
        return rows
    # Preserve all original FIFO identities and service times. Reweight riders
    # boarded at the same route/time in the stable order of the source ledger.
    passengers = defaultdict(list)
    for ride in sorted(
        rides, key=lambda r: (r.board_sec, r.route, r.vehicle, r.dest, r.alight_sec)
    ):
        passengers[ride.route, int(ride.board_sec // 60)].extend(
            [factors.get(ride_cell(ride), 1.0)] * int(ride.passengers)
        )
    by_slot = defaultdict(list)
    for (route, uid), t in trips.items():
        by_slot[route, int(t // 60)].append(uid)
    prefix = {}
    for route in {r for r, _ in trips}:
        weights = [None] * sum(
            len(ids) for (r, _), ids in by_slot.items() if r == route
        )
        for (r, m), ids in by_slot.items():
            if r == route:
                values = passengers[r, m]
                if len(values) != len(ids):
                    raise ValueError("Card and FIFO boarding cohorts disagree")
                for uid, w in zip(sorted(ids), values, strict=True):
                    weights[uid] = w
        sums = [0.0]
        for w in weights:
            sums.append(sums[-1] + w)
        prefix[route] = sums
    served = defaultdict(int)
    out = []
    for row in rows:
        r = row["route"]
        sums = prefix.get(r, [0.0])
        i = served[r]
        b = row["board"]
        q = row["queue_before"]
        new_board = sums[i + b] - sums[i]
        new_before = sums[i + q] - sums[i]
        left = sums[i + q] - sums[i + b]
        out.append(
            {
                **row,
                "board": new_board,
                "queue_before": new_before,
                "queue_left": left,
                "possible_capacity_residual": left
                if row["possible_capacity_residual"]
                else 0.0,
                "large_queue": new_before >= 5,
            }
        )
        served[r] += b
    return out


def scenario(day, mode, service, donor, seed):
    rides, source = previous.run(day, mode, service, donor, seed)
    factors = {}
    branch = "legacy"
    if (
        mode == "forecast"
        and source.isdigit()
        and date.fromisoformat(day).weekday() == 3
    ):
        by_source, branch, _ = protected_forecast(day)
        factors = {k: w for (d, k), w in by_source.items() if d == source}
        branch = "guarded" if factors else "legacy"
    # Replay remains exact even after a new calibration is published.
    queue = (
        weighted_queue(source, service, factors, previous.observed(source)[0])
        if source.isdigit()
        else []
    )
    weighted = tuple(
        replace(r, passengers=r.passengers * factors.get(ride_cell(r), 1.0))
        if factors and previous.at_target(r)
        else r
        for r in rides
    )
    other = defaultdict(float)
    if mode == "forecast" and source.isdigit():
        other.update(dated_supplement(day))
        if other and branch == "legacy":
            branch = "background_only"
    for old, new in zip(rides, weighted, strict=True):
        key = (old.route, old.dest, int(old.alight_sec // 3600))
        if old.passengers != new.passengers and key in downstream_grid():
            other[key] += old.passengers - new.passengers
    if queue:
        total = sum(r.passengers for r in weighted if previous.at_target(r))
        if not isclose(total, sum(row["board"] for row in queue), abs_tol=1e-6):
            raise ValueError("Ride and queue boardings disagree")
    return weighted, queue, branch, source, dict(other)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("forecast", "replay", "point"))
    p.add_argument("day")
    p.add_argument("--service", choices=("peak", "regular"), default="peak")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--donor", choices=previous.TRAIN)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--queue-output", type=Path)
    a = p.parse_args()
    day = date.fromisoformat(a.day).strftime("%Y%m%d")
    if a.mode == "point":
        factors, branch, donors = protected_forecast(day)
        if (
            len(donors) != 3
            or date.fromisoformat(day).weekday() != 3
            or a.donor
            or a.queue_output
        ):
            p.error(
                "Point estimates require a Thursday with all three released source weeks; no individual donor or queue file"
            )
        prior = mean_cells(donors)
        from collections import Counter

        expected = Counter()
        for d in donors:
            for k, n in cells(d).items():
                expected[k] += n * factors.get((d, k), 1.0) / len(donors)
        old = with_background(prior, prior, a.service)
        supplement = dated_supplement(day)
        new = with_background(prior, expected, a.service, supplement)
        if supplement and branch == "legacy":
            branch = "background_only"
        with a.output.open("w", encoding="utf-8-sig", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(("model", "date", "metric", "previous", "estimate"))
            for key in sorted(old.keys() | new.keys()):
                writer.writerow(
                    (VERSION, day, "/".join(map(str, key)), old[key], new[key])
                )
        print(
            json.dumps(
                {
                    "model": VERSION,
                    "branch": branch,
                    "previous": old["total",],
                    "estimate": new["total",],
                }
            )
        )
        return
    rides, queue, branch, source, other = scenario(
        day, a.mode, a.service, a.donor, a.seed
    )
    qp = a.queue_output or a.output.with_name(a.output.name + ".queue.csv")
    bg = a.output.with_name(a.output.name + ".other-alightings.csv")
    if len({p.resolve() for p in (a.output, qp, bg)}) != 3 or (
        a.queue_output and not queue
    ):
        p.error(
            "Specify distinct outputs and a Thursday case when requesting a queue file"
        )
    opener = gzip.open if a.output.suffix == ".gz" else open
    with opener(a.output, "wt", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(
            out,
            fieldnames=["model", "day", "mode", *previous.Ride.__dataclass_fields__],
        )
        writer.writeheader()
        for ride in sorted(
            rides, key=lambda r: (r.board_sec, r.route, r.origin, r.vehicle, r.dest)
        ):
            writer.writerow(dict(model=VERSION, day=day, mode=a.mode, **asdict(ride)))
    if queue:
        from queue_inference import write_log

        write_log(qp, [dict(day=day, mode=a.mode, template=source, **r) for r in queue])
    with bg.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            (
                "route",
                "alighting_stop",
                "alighting_hour",
                "additional_other_origin_mass",
                "reattributed_from_pilot",
                "historical_other_origin_supplement",
            )
        )
        supplement = (
            dated_supplement(day) if a.mode == "forecast" and source.isdigit() else {}
        )
        writer.writerows(
            (*k, v, v - supplement.get(k, 0.0), supplement.get(k, 0.0))
            for k, v in sorted(other.items())
        )
    print(
        json.dumps(
            {
                "model": VERSION,
                "branch": branch,
                "source": source,
                "boardings": sum(r.passengers for r in rides if previous.at_target(r)),
                "queue_output": str(qp) if queue else None,
                "other_alightings": str(bg),
            }
        )
    )


if __name__ == "__main__":
    main()
