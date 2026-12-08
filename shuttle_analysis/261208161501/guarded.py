"""Point forecasts of fare-paid demand. Use only data released before the forecast date."""

import json
import sys
from collections import Counter
from datetime import date, timedelta
from functools import cache, lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "261208155521"))
import model as previous
from cards import END, NEIGHBOR, START, TARGET, TRAIN

VERSION = "R261208161501"
GUARD_DAYS = ("20260910", "20260917", "20261008", "20261015", "20261126", "20261203")
BLIND = ("20261022", "20261029")
CONTROL_DAYS = tuple(sorted((*GUARD_DAYS, *BLIND)))
EXTERNAL = ("20260903", "20261001")
SPRING = ("20260528", "20260604")


@cache
def data(day):
    return json.loads((HERE / "inputs" / f"{day}.json").read_bytes())


def cells(day):
    return Counter({tuple(row[:-1]): row[-1] for row in data(day)["trips"]})


def released(day):
    # Catalogue labels use the fourth calendar day after collection; use the next day.
    return date.fromisoformat(day) + timedelta(days=5)


def template_days(day):
    return tuple(d for d in TRAIN if released(d) <= date.fromisoformat(day))


def ride_cell(ride):
    return (
        ride.route,
        int((ride.board_sec - START) // 900),
        ride.dest,
        int(ride.alight_sec // 3600),
    )


@lru_cache(maxsize=1)
def downstream_grid():
    paths = previous.network()["city_route_stops"]
    return {
        (rid, s["id"], h)
        for rid, stops in paths.items()
        for i, node in enumerate(stops)
        if node["id"] == TARGET
        for s in stops[i + 1 :]
        for h in range(19, 22)
    }


def keys(cell):
    route, q, dest, h = cell
    direction = previous.GROUPS.get(dest, "other")
    groups = [
        ("total",),
        ("route", route),
        ("quarter", q),
        ("direction", direction),
        ("route_quarter", route, q),
        ("direction_quarter", direction, q),
        ("cell", *cell),
    ]
    if dest != "unknown" and h >= 0:
        groups.append(("alight", dest, h))
    if (route, dest, h) in downstream_grid():
        groups.append(("downstream", route, dest, h))
        groups.append(("cohort_route_alight", route, dest, h))
    return groups


@lru_cache(maxsize=2)
def background(service):
    sums = Counter()
    rides = previous.baseline(previous.BASE, service, "thu")
    for r in rides:
        if previous.at_target(r):
            continue
        if r.origin == NEIGHBOR and START <= r.board_sec < END:
            sums["neighbor",] += r.passengers
        key = (r.route, r.dest, int(r.alight_sec // 3600))
        if key in downstream_grid():
            sums["downstream", *key] += r.passengers
    return sums


def aggregate(counts, service):
    totals = background(service).copy()
    for cell, n in counts.items():
        for key in keys(cell):
            totals[key] += n
    return totals


def actual(day):
    report = Counter()
    profile = data(day)
    for cell, n in cells(day).items():
        for key in keys(cell):
            if key[0] != "downstream":
                report[key] += n
    for r, d, h, n in profile["downstream"]:
        report["downstream", r, d, h] = n
    for r, d, h in downstream_grid():
        # Include observed zeroes in the fixed evaluation grid used by the parent R.
        report["downstream", r, d, h] += 0
        report["other_origin", r, d, h] = (
            report["downstream", r, d, h] - report["cohort_route_alight", r, d, h]
        )
        if report["other_origin", r, d, h] < 0:
            raise ValueError("The pilot cohort exceeds all-origin alightings")
    report["neighbor",] = sum(
        n for s, h, n in profile["totals"] if s == NEIGHBOR and h == 19
    )
    return report


def mean_cells(donors):
    pooled = Counter()
    for d in donors:
        pooled.update(cells(d))
    return Counter({cell: n / len(donors) for cell, n in pooled.items()})


@lru_cache(maxsize=32)
def fit(donors, guards):
    """Bound every source scenario and the equally weighted point forecast."""
    if len(guards) < 2:
        return {}
    truth = [actual(d) for d in guards]
    budgets = {}
    for d in (*donors, "mean"):
        reference = mean_cells(donors) if d == "mean" else cells(d)
        for service in ("regular", "peak"):
            for key, prior in aggregate(reference, service).items():
                if key[0] == "downstream":
                    # Transfer origin attribution only within undercounted background.
                    # Its measured mass is all origins less this particular boarding cohort.
                    old_background = background(service)[key]
                    room = max(
                        0.0,
                        min(x[key] - x["cohort_route_alight", *key[1:]] for x in truth)
                        - old_background,
                    )
                else:
                    room = max(0.0, prior - max(x[key] for x in truth))
                budgets[d, key] = min(budgets.get((d, key), room), room)
    factors = {}
    supported = set.intersection(
        *[
            {(dest, h) for _, _, dest, h in cells(d) if dest != "unknown" and h >= 0}
            for d in donors
        ]
    )
    for d in donors:
        reference = cells(d)
        for cell in sorted(reference, key=lambda k: (-reference[k], k)):
            if cell[2:] not in supported:
                continue
            base = reference[cell]
            affected = keys(cell)
            amount = min(
                0.25 * base,
                *(budgets[d, k] for k in affected),
                *(budgets["mean", k] * len(donors) for k in affected),
            )
            if amount < 1e-8:
                continue
            factors[d, cell] = 1.0 - amount / base
            for k in affected:
                budgets[d, k] -= amount
                budgets["mean", k] -= amount / len(donors)
    return factors


def adjust(counts, factors):
    return Counter({k: n * factors.get(k, 1.0) for k, n in counts.items()})


def transferred(prior, updated):
    result = Counter()
    for r, q, d, h in prior.keys() | updated.keys():
        if (r, d, h) in downstream_grid():
            result[r, d, h] += prior[r, q, d, h] - updated[r, q, d, h]
    return Counter({k: v for k, v in result.items() if abs(v) > 1e-9})


@lru_cache(maxsize=16)
def background_supplement(guards):
    """Fill only chronically missing other-origin alightings, separately from campus demand."""
    if len(guards) < 5:
        return {}
    truths = [actual(d) for d in guards]
    supplies = [background(s) for s in ("peak", "regular")]
    donors = [aggregate(cells(d), "peak") for d in TRAIN]
    supplements = {}
    for k in downstream_grid():
        down = ("downstream", *k)
        if any(c[down] > 1e-9 for c in supplies):
            continue
        cohort = max(s["cohort_route_alight", *k] for s in donors)
        others = [t["other_origin", *k] for t in truths]
        # Reserve space for the largest possible pilot-to-background reattribution.
        room = min(min(others) - 0.25 * cohort, min(t[down] for t in truths) - cohort)
        if room >= 8 and max(others) <= 3 * min(others):
            supplements[k] = 0.25 * room
    return supplements


def dated_supplement(day):
    available = tuple(
        d for d in (*TRAIN, *CONTROL_DAYS) if released(d) <= date.fromisoformat(day)
    )
    return (
        background_supplement(available)
        if len(template_days(day)) == len(TRAIN)
        else {}
    )


def with_background(prior, updated, service, supplement=None):
    result = aggregate(updated, service)
    for k in downstream_grid():
        result["downstream", *k] += 0.0
        result["other_origin", *k] += 0.0
    corrections = transferred(prior, updated)
    corrections.update(supplement or {})
    for k, n in background(service).items():
        if k[0] == "downstream":
            result["other_origin", *k[1:]] = n
    for k, n in corrections.items():
        result["downstream", *k] += n
        result["other_origin", *k] += n
    return result


def prior_hour(day):
    return next(n for stop, h, n in data(day)["totals"] if stop == TARGET and h == 18)


def recent_low(day, donors, available):
    prev = (date.fromisoformat(day) - timedelta(days=7)).strftime("%Y%m%d")
    if prev not in available or released(prev) > date.fromisoformat(day):
        return False
    return sum(cells(prev).values()) < sum(mean_cells(donors).values())


def regime_fit(donors, guards, known, signal, day, prior=None):
    if signal == "prior_hour":
        if prior is None or prior < 0:
            raise ValueError(
                "Provide the same stop's measured 18:00–18:59 paid boardings"
            )
        cutoff = min(prior_hour(d) for d in donors)
        if prior >= cutoff:
            return {}
        matching = [d for d in guards if prior_hour(d) < cutoff]
    elif signal == "previous_week":
        if not recent_low(day, donors, known):
            return {}
        matching = [d for d in guards if recent_low(d, donors, known)]
    else:
        raise ValueError(signal)
    return fit(tuple(donors), tuple(matching))


def forecast_policy(day, signal, prior=None):
    donors = template_days(day)
    if len(donors) != len(TRAIN):
        return {}, "legacy", donors
    past = [d for d in CONTROL_DAYS if released(d) <= date.fromisoformat(day)]
    known = {
        p.stem
        for p in (HERE / "inputs").glob("*.json")
        if (p.stem in (*TRAIN, *CONTROL_DAYS) or p.stem > max(CONTROL_DAYS))
        and released(p.stem) <= date.fromisoformat(day)
    }
    factors = regime_fit(
        donors,
        past,
        known,
        signal,
        day,
        prior,
    )
    return factors, "guarded" if factors else "legacy", donors


def protected_forecast(day):
    return forecast_policy(day, "previous_week")
