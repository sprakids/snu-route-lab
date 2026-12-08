"""Estimate the mean load per passage for each directed campus bus section and hour."""
import argparse
import csv
import gzip
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from pathlib import Path

from campus import HERE, ROOT, match_edge, sections

VERSION = "R261208164932"
WEEK = ("mon", "tue", "wed", "thu", "fri")
CHUSEOK = {"20260924", "20260925", "20260926"}
BASE_DIR = ROOT / "261127183058/runs/V13"


@dataclass(frozen=True, slots=True)
class Observation:
    day: str
    released: str
    load: int
    runs: int


@cache
def observations():
    history, measured = defaultdict(list), {}
    with gzip.open(HERE / "campus_hours.csv.gz", "rt", encoding="utf8", newline="") as f:
        for row in csv.DictReader(f):
            if not row["load"] or not row["runs"] or int(row["runs"]) <= 0:
                continue
            day = row["day"]
            key = row["route"], int(row["sequence"]), int(row["hour"])
            obs = Observation(day, max(row["load_published"], row["runs_published"]), int(row["load"]), int(row["runs"]))
            if (day, key) in measured:
                raise ValueError("Non-unique hourly load")
            measured[day, key] = obs
            if day not in CHUSEOK:
                history[date.fromisoformat(day).weekday(), key].append(obs)
    return history, measured


@cache
def network_data():
    path = BASE_DIR / "peak-thu/common.json.gz"
    with gzip.open(path, "rt", encoding="utf8") as f:
        data = json.load(f)
    return data["city_route_stops"], {r["route_id"]:r["passenger_capacity"] for r in data["city_services"]}


def case_events(case):
    with gzip.open(BASE_DIR / case / f"audit-{case}.json.gz", "rt", encoding="utf8") as f:
        events = json.load(f)["events"]
    net, _ = network_data()
    for t, _, vehicle, cap, before, off, boarded, onboard, _, _, _, rid, i in events:
        if rid not in net or i + 1 >= len(net[rid]):
            continue
        stop = net[rid][i]
        section = match_edge(rid, stop["seq"], stop["id"], net[rid][i+1]["id"])
        if not section:
            continue
        if abs(before-off+boarded-onboard) > 1e-5 or not -1e-6 <= onboard <= cap + 1e-6:
            raise ValueError("Invalid simulated load")
        hour = int(t//3600)
        if 0 <= hour < 24:
            yield (rid,section["sequence"],hour), t, vehicle, onboard


@cache
def simulated(case):
    totals = defaultdict(lambda: [0.0, 0])
    for key, _, _, onboard in case_events(case):
        totals[key][0] += onboard
        totals[key][1] += 1
    return {key: total / count for key, (total,count) in totals.items()}


def hour_estimate(samples, baseline):
    if len(samples) < 3:
        return baseline, None, 0 if baseline is not None else None
    total_runs = sum(o.runs for o in samples)
    hist = sum(o.load for o in samples) / total_runs
    if baseline is None:
        return hist, hist, 1
    # Choose how strongly to trust history on past dates only. Each date counts once.
    # Withhold each complete date when computing its reference mean.
    total_load = sum(o.load for o in samples)
    def loss(weight):
        return sum(abs((1-weight)*baseline + weight*(total_load-o.load)/(total_runs-o.runs)
                       - o.load/o.runs) for o in samples)
    weight = min((0, 0.5, 1), key=loss)
    return (1-weight)*baseline + weight*hist, hist, weight


def predict(day, service="peak"):
    dt = date.fromisoformat(day)
    day = dt.strftime("%Y%m%d")
    if dt.weekday() > 4 or day in CHUSEOK:
        raise ValueError("The current R simulation covers teaching weekdays")
    case = service + "-" + WEEK[dt.weekday()]
    history, _ = observations()
    old = simulated(case)
    _, capacities = network_data()
    lower = (dt-timedelta(days=70)).strftime("%Y%m%d")
    rows = {}
    for (rid, seq), edge in sections().items():
        for hour in range(24):
            key = rid, seq, hour
            eligible = [o for o in history.get((dt.weekday(), key), ())
                        if lower <= o.day < day and o.released < day]
            samples = sorted(eligible, key=lambda o:o.day)[-6:]
            estimate, hist, weight = hour_estimate(samples, old.get(key))
            capacity = capacities.get(rid)
            rows[key] = dict(model=VERSION, date=day, service=service, route=rid, name=edge["name"], scope=edge["scope"],
                             origin=edge["origin"], destination=edge["dest"], sequence=seq, hour=hour,
                             model_only=old.get(key), historical_per_pass=hist, estimated_per_pass=estimate,
                             history_weight=weight, history_days=len(samples), history_runs=sum(o.runs for o in samples),
                             last_input_release=max((o.released for o in samples), default=None),
                             model_capacity_assumption=capacity,
                             historical_mean_above_assumed_capacity=(hist>capacity if hist is not None and capacity else None))
    return rows


def write_table(path, rows):
    iterator = iter(rows)
    first = next(iterator)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(first))
        writer.writeheader()
        writer.writerow(first)
        writer.writerows(iterator)


def with_replay(rows, day):
    measured = observations()[1]
    for key, row in rows.items():
        obs = measured.get((day, key))
        yield dict(**row, recorded_load_sum=obs.load if obs else None, recorded_runs=obs.runs if obs else None,
                   recorded_per_pass=obs.load/obs.runs if obs else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day")
    parser.add_argument("--service", choices=("regular", "peak"), default="peak")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--events", type=Path, help="Attach section-hour estimates to each simulated departure")
    args = parser.parse_args()
    if args.events and args.events.resolve() == args.output.resolve():
        parser.error("Use separate paths for hourly and departure output")
    rows = predict(args.day, args.service)
    write_table(args.output, rows.values())
    if args.events:
        case = args.service + "-" + WEEK[date.fromisoformat(args.day).weekday()]
        write_table(args.events, (dict(**rows[key], second=t, simulation_vehicle=v, simulated_individual_onboard=n)
                                  for key,t,v,n in case_events(case)))


if __name__ == "__main__":
    main()
