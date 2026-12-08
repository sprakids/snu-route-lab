"""Compare old and new forecasts on identical dates, cases, metrics, and information cutoffs."""

import csv
import json
from collections import Counter, defaultdict
from math import isclose
from statistics import mean

from forecast import scenario
from guarded import (
    CONTROL_DAYS,
    EXTERNAL,
    HERE,
    SPRING,
    TRAIN,
    actual,
    adjust,
    background_supplement,
    cells,
    dated_supplement,
    downstream_grid,
    forecast_policy,
    mean_cells,
    previous,
    prior_hour,
    regime_fit,
    with_background,
)
from reconcile import extract_margins, reconcile

OUT = HERE / "results"


def write(name, rows):
    with (OUT / name).open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def average(items):
    pooled = Counter()
    for counts in items:
        pooled.update(counts)
    return Counter({k: n / len(items) for k, n in pooled.items()})


def main():
    OUT.mkdir(exist_ok=True)
    source = {d: cells(d) for d in TRAIN}
    for d in (*TRAIN, "20261126", "20261203"):
        raw = Counter()
        from guarded import ride_cell

        for r in previous.observed(d)[0]:
            raw[ride_cell(r)] += r.passengers
        assert raw == cells(d)
    daily = []
    detail = []
    summaries = []
    failures = []

    def score(split, mode, day, service, template, prior, new, truth):
        a = with_background(prior, prior, service)
        if split == "date_ordered":
            supplement = dated_supplement(day)
        elif split == "masked_joint":
            supplement = {}
        else:
            supplement = background_supplement((*TRAIN, *CONTROL_DAYS))
        b = with_background(prior, new, service, supplement)
        metrics = defaultdict(list)
        improved = worse = 0
        for k in sorted(a.keys() | b.keys() | truth.keys()):
            before, after = a[k], b[k]
            err0, err1 = abs(before - truth[k]), abs(after - truth[k])
            metrics[k[0]].append((err0, err1))
            if abs(after - before) < 1e-8:
                continue
            worse += int(err1 > err0 + 1e-8)
            improved += int(err1 < err0 - 1e-8)
            detail.append(
                {
                    "split": split,
                    "mode": mode,
                    "date": day,
                    "service": service,
                    "template": template,
                    "metric": "/".join(map(str, k)),
                    "actual": truth[k],
                    "old": before,
                    "new": after,
                    "old_abs_error": err0,
                    "new_abs_error": err1,
                }
            )
        for fam, v in metrics.items():
            summaries.append(
                {
                    "split": split,
                    "mode": mode,
                    "date": day,
                    "service": service,
                    "template": template,
                    "metric": fam,
                    "n": len(v),
                    "old_mae": mean(x for x, y in v),
                    "new_mae": mean(y for x, y in v),
                }
            )
        daily.append(
            {
                "split": split,
                "mode": mode,
                "date": day,
                "service": service,
                "template": template,
                "actual": truth["total",],
                "old": a["total",],
                "new": b["total",],
                "improved": improved,
                "worsened": worse,
                "checked": sum(map(len, metrics.values())),
            }
        )
        if worse:
            failures.append((split, mode, day, service, template, worse))

    for day in (*CONTROL_DAYS, *EXTERNAL, *SPRING):
        truth = actual(day)
        for signal in ("previous_week", "prior_hour"):
            hour = prior_hour(day) if signal == "prior_hour" else None
            if day in ("20261126", "20261203"):
                by, _, _ = forecast_policy(day, signal, hour)
                blocks = [("date_ordered", by)]
            else:
                blocks = []
            known = {
                *CONTROL_DAYS,
                *TRAIN,
            }  # comparison labels from the external dates never enter fitting
            if day in SPRING:
                known.update(d for d in SPRING if d < day)
            full = regime_fit(TRAIN, CONTROL_DAYS, known, signal, day, hour)
            blocks.append(
                (
                    "earlier_external" if day in (*EXTERNAL, *SPRING) else "regression",
                    full,
                )
            )
            for split, factors in blocks:
                updated = {
                    d: adjust(v, {k: n for (s, k), n in factors.items() if s == d})
                    for d, v in source.items()
                }
                for service in ("peak", "regular"):
                    for d in TRAIN:
                        score(
                            split, signal, day, service, d, source[d], updated[d], truth
                        )
                    score(
                        split,
                        signal,
                        day,
                        service,
                        "mean",
                        average(source.values()),
                        average(updated.values()),
                        truth,
                    )
        for service in ("peak", "regular"):
            baseline = mean_cells(TRAIN)
            result = reconcile(baseline, extract_margins(day), service)
            score(
                "masked_joint",
                "card_margins",
                day,
                service,
                "mean",
                baseline,
                result,
                truth,
            )

    checks = []
    for service in ("regular", "peak"):
        for d in TRAIN:
            orig, source_day = previous.run("20261210", "forecast", service, d)
            new, queue, branch, src, other = scenario(
                "20261210", "forecast", service, d, 0
            )
            assert src == source_day and len(orig) == len(new)
            for r, s in zip(orig, new, strict=True):
                assert 0 < s.passengers <= r.passengers + 1e-8
                if not previous.at_target(r):
                    assert r == s
            traced = Counter(other)
            prior = Counter()
            for old_ride, new_ride in zip(orig, new, strict=True):
                k = (old_ride.route, old_ride.dest, int(old_ride.alight_sec // 3600))
                if k in downstream_grid():
                    traced[k] += new_ride.passengers
                    prior[k] += old_ride.passengers
            floor = dated_supplement("20261210")
            assert all(
                isclose(traced[k], prior[k] + floor.get(k, 0.0), abs_tol=1e-7)
                for k in downstream_grid()
            )
            assert all(
                r["queue_left"] >= -1e-8
                and isclose(
                    r["queue_before"] - r["board"], r["queue_left"], abs_tol=1e-7
                )
                for r in queue
            )
            checks.append(
                {
                    "service": service,
                    "template": d,
                    "branch": branch,
                    "unchanged_other_legs": sum(
                        not previous.at_target(r) for r in orig
                    ),
                    "pilot_boardings": sum(
                        r.passengers for r in new if previous.at_target(r)
                    ),
                    "other_origin_mass": sum(other.values()),
                }
            )
        for d in ("20261126", "20261203"):
            orig, src = previous.run(d, "replay", service)
            new, queue, _, _, other = scenario(d, "replay", service, None, 0)
            from queue_inference import queue_run

            assert orig == new and queue == queue_run(src, service)[0] and not other
    write("daily.csv", daily)
    write("changed_cells.csv", detail)
    write("metrics.csv", summaries)
    write("conservation.csv", checks)
    with (HERE.parent / "261208155521/results/scores.csv").open(
        encoding="utf-8-sig"
    ) as f:
        published = {
            r["date"]: r for r in csv.DictReader(f) if r["model"] == previous.VERSION
        }
    for row in summaries:
        if (
            row["split"] == "date_ordered"
            and row["mode"] == "previous_week"
            and row["service"] == "peak"
            and row["template"] == "mean"
            and row["metric"] in ("downstream", "total")
        ):
            key = (
                "all_origins_downstream"
                if row["metric"] == "downstream"
                else "target_boardings"
            )
            assert isclose(
                row["old_mae"], float(published[row["date"]][key]), abs_tol=1e-7
            )
    (OUT / "validation.json").write_text(
        json.dumps(
            {
                "failures": [f for f in failures if f[1] != "prior_hour"],
                "rejected_prior_hour_failures": [
                    f for f in failures if f[1] == "prior_hour"
                ],
                "total_comparisons": sum(r["checked"] for r in daily),
            },
            indent=2,
        ),
        encoding="utf8",
    )
    print("Regressions including the rejected prior-hour experiment:", failures)
    for row in daily:
        if (
            row["service"] == "peak"
            and row["template"] == "mean"
            and (
                row["split"] == "date_ordered"
                or row["date"] in EXTERNAL
                or (
                    row["split"] == "masked_joint"
                    and row["date"] in ("20261126", "20261203")
                )
            )
        ):
            print(
                row["split"],
                row["mode"],
                row["date"],
                row["actual"],
                round(row["old"], 2),
                round(row["new"], 2),
                row["improved"],
                row["worsened"],
            )
    if any(f[1] != "prior_hour" for f in failures):
        raise SystemExit("Review regressions before using a new policy")


if __name__ == "__main__":
    main()
