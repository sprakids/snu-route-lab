"""Estimate missing quarter-by-alighting-stop counts from complete same-day margins."""

import argparse
import csv
import json
from collections import Counter
from datetime import date
from pathlib import Path

from guarded import (
    TARGET,
    TRAIN,
    aggregate,
    background,
    cells,
    data,
    downstream_grid,
    keys,
    mean_cells,
    previous,
    transferred,
)


def extract_margins(day):
    """Group away the held-out quarter × destination joint distribution."""
    boards = Counter()
    destinations = Counter()
    for (r, q, d, h), n in cells(day).items():
        boards[r, q] += n
        destinations[r, d, h] += n
    return {
        "date": day,
        "stop": TARGET,
        "hour": 19,
        "complete_pilot_margins": True,
        "boards": [[*k, n] for k, n in sorted(boards.items())],
        "destinations": [[*k, n] for k, n in sorted(destinations.items())],
        "complete_downstream": True,
        "downstream": data(day)["downstream"],
    }


def counts(rows, arity):
    result = Counter()
    for row in rows:
        if len(row) != arity + 1 or type(row[-1]) is not int or row[-1] < 0:
            raise ValueError("Invalid marginal count")
        key = tuple(row[:-1])
        if key in result:
            raise ValueError("Duplicate marginal cell")
        result[key] = row[-1]
    return result


def reconcile(prior, margins, service="peak"):
    if (
        margins.get("complete_pilot_margins") is not True
        or margins.get("stop") != TARGET
        or margins.get("hour") != 19
        or date.fromisoformat(margins["date"]).weekday() != 3
    ):
        raise ValueError(
            "Complete Thursday 19h margins for stop 120000173 are required"
        )
    rows = counts(margins["boards"], 2)
    cols = counts(margins["destinations"], 3)
    if any(not isinstance(q, int) or q not in range(4) for r, q in rows):
        raise ValueError("Invalid quarter")
    routes = {k[0] for k in set(rows) | set(cols) | set(prior)}
    downstream = counts(margins.get("downstream", []), 3)
    if downstream and margins.get("complete_downstream") is not True:
        raise ValueError("Downstream coverage must be specified")
    directions = Counter()
    route_totals = {}
    for r in routes:
        route_totals[r] = sum(rows[r, q] for q in range(4))
        if route_totals[r] != sum(n for (rr, d, h), n in cols.items() if rr == r):
            raise ValueError(f"Boarding and destination margins differ for {r}")
    for (r, d, h), n in cols.items():
        directions[r, previous.GROUPS.get(d, "other")] += n

    old = aggregate(prior, service)
    lower = Counter()
    upper = Counter()

    def exact(k, n):
        lower[k] = upper[k] = n

    exact(("total",), sum(route_totals.values()))
    candidates = set(prior)
    for r, volume in route_totals.items():
        exact(("route", r), volume)
        for q in range(4):
            exact(("route_quarter", r, q), rows[r, q])
            for direction in ("snu", "nak", "other"):
                k = ("direction_quarter", direction, q)
                lower[k] += max(0, rows[r, q] + directions[r, direction] - volume)
                upper[k] += min(rows[r, q], directions[r, direction])
        for rr, d, h in cols:
            if rr == r:
                candidates.update((r, q, d, h) for q in range(4))
    for q in range(4):
        exact(("quarter", q), sum(rows[r, q] for r in routes))
    for direction in ("snu", "nak", "other"):
        exact(("direction", direction), sum(directions[r, direction] for r in routes))
    for (r, d, h), n in cols.items():
        if d != "unknown" and h >= 0:
            lower["alight", d, h] += n
            upper["alight", d, h] += n
        exact(("cohort_route_alight", r, d, h), n)
    bg = background(service)
    for r, d, h in downstream_grid():
        k = ("downstream", r, d, h)
        # A target correction has the opposite sign for the unlocated remainder.
        # Hold the all-origin total constant while moving the remainder only towards
        # the separately derived observation for all other boarding origins/times.
        if margins.get("complete_downstream") is True:
            other = downstream[r, d, h] - cols[r, d, h]
            if other < 0:
                raise ValueError(
                    "Incompatible downstream and pilot destination margins"
                )
            exact(k, old[k] + bg[k] - other)
        else:
            exact(k, old[k])
    for cell in candidates:
        r, q, d, h = cell
        a, b = rows[r, q], cols[r, d, h]
        lower["cell", *cell] = max(0, a + b - route_totals[r])
        upper["cell", *cell] = min(a, b)

    # Movement is allowed only to the closest edge of each feasible interval.
    # This protects each compatible hidden truth, including the old exact matches.
    changed = Counter()
    estimates = prior.copy()
    moves = []
    for cell in candidates:
        k = ("cell", *cell)
        delta = max(0, lower[k] - old[k]) + min(0, upper[k] - old[k])
        if abs(delta) > 1e-9:
            moves.append((-abs(delta), cell, delta))

    def improve(parts):
        net = Counter()
        for cell, sign in parts:
            for k in keys(cell):
                net[k] += sign
        room = []
        for k, m in net.items():
            if m > 0:
                room.append((max(0.0, lower[k] - old[k]) - changed[k]) / m)
            if m < 0:
                room.append((min(0.0, upper[k] - old[k]) - changed[k]) / m)
        step = min(room, default=0.0)
        if step > 1e-8:
            for cell, sign in parts:
                estimates[cell] += sign * step
            for k, m in net.items():
                changed[k] += m * step

    moves.sort()
    for _, cell, delta in moves:
        improve([(cell, 1 if delta > 0 else -1)])
    # Paired transfers can preserve a pinned total while correcting two cells.
    for _, lo, inc in moves:
        if inc > 0 and estimates[lo] < lower["cell", *lo] - 1e-8:
            for _, hi, dec in moves:
                if dec < 0 and estimates[hi] > upper["cell", *hi] + 1e-8:
                    improve([(lo, 1), (hi, -1)])
    for k, dx in changed.items():
        if (
            not min(0.0, upper[k] - old[k]) - 1e-7
            <= dx
            <= max(0.0, lower[k] - old[k]) + 1e-7
        ):
            raise ArithmeticError(f"Uncertified move in {k}")
    return estimates


def write_table(path, prior, updated, profile):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            (
                "route",
                "boarding_quarter",
                "alighting_stop",
                "alighting_hour",
                "prior",
                "estimate",
            )
        )
        for k in sorted(set(prior) | set(updated)):
            writer.writerow((*k, prior[k], updated[k]))
    with path.with_name(path.name + ".other-alightings.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as out:
        writer = csv.writer(out)
        writer.writerow(
            ("route", "alighting_stop", "alighting_hour", "other_origin_adjustment")
        )
        writer.writerows(
            (*k, v) for k, v in sorted(transferred(prior, updated).items())
        )
    measured_boards = counts(profile["boards"], 2)
    measured_dests = counts(profile["destinations"], 3)
    assigned_boards = Counter()
    assigned_dests = Counter()
    for (r, q, d, h), n in updated.items():
        assigned_boards[r, q] += n
        assigned_dests[r, d, h] += n
    with path.with_name(path.name + ".margins.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as out:
        writer = csv.writer(out)
        writer.writerow(
            (
                "measure",
                "group",
                "card_count",
                "guarded_estimate_sum",
                "unallocated_difference",
            )
        )
        for label, measured, modeled in (
            ("boarding", measured_boards, assigned_boards),
            ("destination", measured_dests, assigned_dests),
        ):
            for k in sorted(measured.keys() | modeled.keys()):
                writer.writerow(
                    (
                        label,
                        "/".join(map(str, k)),
                        measured[k],
                        modeled[k],
                        measured[k] - modeled[k],
                    )
                )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("margins", type=Path, nargs="?")
    p.add_argument(
        "--export-margins",
        metavar="YYYYMMDD",
        help="Export aggregate inputs only for a research example",
    )
    p.add_argument("--service", choices=("regular", "peak"), default="peak")
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.export_margins:
        if args.margins:
            p.error("Choose either an input file or --export-margins")
        args.output.write_text(
            json.dumps(extract_margins(args.export_margins), separators=(",", ":")),
            encoding="utf8",
        )
        raise SystemExit(0)
    if not args.margins:
        p.error("Provide a file with complete marginal counts")
    profile = json.loads(args.margins.read_bytes())
    from guarded import template_days

    donors = template_days(profile["date"])
    if len(donors) != len(TRAIN):
        p.error(
            "The forecast comparison needs all three previous R donor dates released"
        )
    prior = mean_cells(donors)
    write_table(args.output, prior, reconcile(prior, profile, args.service), profile)
