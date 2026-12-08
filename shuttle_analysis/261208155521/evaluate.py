"""Locked historical validation of paid trips and conditional queue diagnostics."""

import csv
import json
from collections import Counter
from math import isclose
from statistics import mean

from cards import END, HERE, NEIGHBOR, START, TARGET, TEST, TRAIN
from model import (
    BASE,
    GROUPS,
    RELEASE,
    VERSION,
    at_target,
    baseline,
    network,
    observed,
    qualifies,
    replace_cohort,
    run,
)
from queue_inference import queue_run, write_log

OUT = HERE / "results"


def write(name, rows):
    write_log(OUT / name, rows)


def pool(counts):
    keys = set().union(*(c.keys() for c in counts))
    return Counter({k: mean(c[k] for c in counts) for k in keys})


def guard_grid():
    grid = set()
    for rid, ss in network()["city_route_stops"].items():
        ids = [s["id"] for s in ss]
        if TARGET in ids:
            grid.update(
                (rid, s, h) for s in ids[ids.index(TARGET) + 1 :] for h in range(19, 22)
            )
    return sorted(grid)


def measures(rides, grid):
    out = Counter()
    for r in rides:
        if at_target(r):
            cat = GROUPS.get(r.dest, "other")
            out["target", "all"] += r.passengers
            out["direction", cat] += r.passengers
            out["quarter", int((r.board_sec - START) // 900), cat] += r.passengers
            if r.dest != "unknown" and r.alight_sec >= 0:
                out["cohort_alight", r.dest, int(r.alight_sec // 3600)] += r.passengers
        if r.origin == NEIGHBOR and START <= r.board_sec < END:
            out["neighbor", "all"] += r.passengers
        k = r.route, r.dest, int(r.alight_sec // 3600)
        if k in grid:
            out["down", *k] += r.passengers
    return out


def main():
    OUT.mkdir(exist_ok=True)
    grid = set(guard_grid())
    real = {}
    for d in TRAIN + TEST:
        rides, obs = observed(d)
        a = measures(rides, grid)
        a["neighbor", "all"] = sum(obs["neighbor_by_route"].values())
        for rid, s, h, n in obs["downstream"]:
            a["down", rid, s, h] = n
        real[d] = a
    old = baseline(BASE, "peak", "thu")
    refs = {m: measures(baseline(m, "peak", "thu"), grid) for m in (BASE, RELEASE)}
    # Independent check against the earlier evaluation using its published values.
    with (HERE.parent / "261127183058/boardings.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if (
                r["model"] not in refs
                or r["date"] not in TRAIN
                or r["hour"] != "19"
                or r["stop"] != TARGET
            ):
                continue
            k = (
                ("target", "all")
                if r["direction"] == "all"
                else ("direction", r["direction"])
            )
            assert isclose(refs[r["model"]][k], float(r["predicted"]), abs_tol=1e-6)
            assert real[r["date"]][k] == int(r["observed"])
    detail = []
    guards = []
    verification = []
    scores = []
    queue = []
    sensitivity = []
    examples = []
    offnames = {
        s["id"]: s["name"] for ss in network()["city_route_stops"].values() for s in ss
    }
    outside = tuple(r for r in old if not at_target(r))
    guards_list = sorted(grid)
    for d in TRAIN + TEST:
        exact, used = run(d, "replay")
        actual_days = tuple(x for x in TRAIN if x != d)
        samples = []
        for source in actual_days:
            if d in TEST:
                adjusted, donor = run(d, "forecast", donor=source)
                assert donor == source and source < d
            else:
                # Leave-one-date-out diagnostic only. It can use later historical days.
                gate_open = qualifies(actual_days, refs[BASE]["target", "all"])
                adjusted = (
                    replace_cohort(old, observed(source)[0]) if gate_open else old
                )
            samples.append(measures(adjusted, grid))
        prediction = pool(samples)
        replay = measures(exact, grid)
        assert used == d and tuple(r for r in exact if not at_target(r)) == outside
        assert tuple(r for r in exact if at_target(r)) == observed(d)[0]
        assert replay["target", "all"] == real[d]["target", "all"]
        risk_group = "unseen_date" if d in TEST else "leave_one_out"
        cohort_keys = {
            k
            for c in [*refs.values(), real[d], prediction]
            for k in c
            if k[0] == "cohort_alight"
        }
        for name, calc in {
            RELEASE: refs[RELEASE],
            BASE: refs[BASE],
            VERSION: prediction,
        }.items():
            metrics = {}
            for metric, keys in {
                "target_boardings": [("target", "all")],
                "two_station_directions": [("direction", "nak"), ("direction", "snu")],
                "four_quarters_three_alighting_groups": [
                    ("quarter", n, c) for n in range(4) for c in ("nak", "snu", "other")
                ],
                "neighbor_boardings": [("neighbor", "all")],
                "all_origins_downstream": [("down", *k) for k in guards_list],
            }.items():
                metrics[metric] = mean(abs(calc[k] - real[d][k]) for k in keys)
            scores.append(dict(date=d, split=risk_group, model=name, **metrics))
        for k in [
            ("target", "all"),
            ("neighbor", "all"),
            *(("direction", s) for s in ("nak", "snu", "other")),
        ]:
            detail.append(
                {
                    "date": d,
                    "split": risk_group,
                    "measure": "/".join(k),
                    "observed": real[d][k],
                    "v12": refs[RELEASE][k],
                    "prior_r": refs[BASE][k],
                    "new_r": prediction[k],
                    "min_scenario": min(c[k] for c in samples),
                    "max_scenario": max(c[k] for c in samples),
                }
            )
        for k in sorted(cohort_keys):
            guards.append(
                {
                    "date": d,
                    "split": risk_group,
                    "scope": "target_cohort",
                    "route": "",
                    "stop": k[1],
                    "name": offnames.get(k[1], ""),
                    "hour": k[2],
                    "actual": real[d][k],
                    "previous": refs[BASE][k],
                    "predicted": prediction[k],
                    "historical_replay": replay[k],
                }
            )
            assert abs(real[d][k] - replay[k]) < 1e-6
        for rid, s, h in guards_list:
            k = "down", rid, s, h
            guards.append(
                {
                    "date": d,
                    "split": risk_group,
                    "scope": "all_origins",
                    "route": rid,
                    "stop": s,
                    "name": offnames.get(s, ""),
                    "hour": h,
                    "actual": real[d][k],
                    "previous": refs[BASE][k],
                    "predicted": prediction[k],
                    "historical_replay": replay[k],
                }
            )
        verification.append(
            {
                "date": d,
                "baseline_replaced": refs[BASE]["target", "all"],
                "inserted": replay["target", "all"],
                "alighting_unknown": sum(
                    r.passengers
                    for r in observed(d)[0]
                    if r.alight_sec < 0 or r.dest == "unknown"
                ),
                "outside_boarding_legs_preserved": len(outside),
                "paid_leg_conservation": True,
            }
        )
        for service in ("regular", "peak"):
            for scale in (0.5, 1, 1.5):
                log, summary, times = queue_run(d, service, wait_scale=scale)
                _, other, open_times = queue_run(
                    d, service, wait_scale=scale, release=True
                )
                assert set(times) == set(open_times) and all(
                    open_times[k] <= t + 1e-6 for k, t in times.items()
                )
                assert summary["served"] == real[d]["target", "all"] == other["served"]
                sensitivity.append(
                    dict(
                        date=d,
                        service=service,
                        wait_scale=scale,
                        **summary,
                        spare_seat_mean_seconds=other["mean_wait_seconds"],
                    )
                )
                if scale == 1:
                    queue.extend(dict(date=d, service=service, **row) for row in log)
                    if service == "peak":
                        example = max(
                            log, key=lambda row: row["possible_capacity_residual"]
                        )
                        examples.append(dict(date=d, **example))
    write("boarding_comparison.csv", detail)
    write("scores.csv", scores)
    write("downstream.csv", guards)
    write("queue_events.csv", queue)
    write("queue_sensitivity.csv", sensitivity)
    write("largest_residuals.csv", examples)
    write("checks.csv", verification)
    metric_fields = [k for k in scores[0] if k not in ("date", "split", "model")]
    summary = {
        split: {
            name: {
                k: round(
                    mean(
                        r[k]
                        for r in scores
                        if r["model"] == name and r["split"] == split
                    ),
                    4,
                )
                for k in metric_fields
            }
            for name in (RELEASE, BASE, VERSION)
        }
        for split in ("unseen_date", "leave_one_out")
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    print(json.dumps(summary["unseen_date"], indent=2))


if __name__ == "__main__":
    main()
