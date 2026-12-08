"""Counterfactual FIFO waits conditional on the paid riders who boarded in the pilot hour."""

import csv
import hashlib
import random
from bisect import bisect_left
from collections import Counter, defaultdict, deque
from functools import lru_cache
from itertools import groupby, pairwise
from math import floor
from statistics import mean, median

from cards import END, ROOT, START, TARGET
from model import book, network, observed


@lru_cache(maxsize=2)
def supply(service):
    case = f"{service}-thu"
    audit = book(ROOT / f"261127183058/runs/V13/{case}/audit-{case}.json.gz")
    net = network()
    stops = net["city_route_stops"]
    visits = defaultdict(list)
    vehicle_route = {}
    nodes = set()
    for t, node, vehicle, cap, before, off, board, *tail in audit["events"]:
        rid, i = tail[-2:]
        if rid not in stops or stops[rid][i]["id"] != TARGET:
            continue
        nodes.add(node)
        vehicle_route[vehicle] = rid
        if START - 480 <= t < END + 480:
            visits[rid].append(
                (t, cap, max(0, min(cap, cap - before + off)), board, off, tail[1])
            )
    waits = defaultdict(list)
    for w in audit["wait_audit"]:
        if (
            w["node"] in nodes
            and w["outcome"] == "boarded"
            and START - 3600 <= w["end"] < END + 3600
            and w["vehicle"] in vehicle_route
        ):
            sec = max(0, w["end"] - w["ready"])
            waits[vehicle_route[w["vehicle"]]].append((sec, w["weight"]))
    return {r: sorted(v) for r, v in visits.items()}, waits


def card_visits(day):
    rides, data = observed(day)
    visits = defaultdict(list)
    unknown = Counter()
    for r in rides:
        if not r.vehicle:
            unknown[r.route, r.board_sec] += r.passengers
    for (rid, t), n in unknown.items():
        visits[rid].append((t, n, 0, "unidentified_boarding", t, t, {t: n}))
    for rid, _, tags in data["passage_tags"]:
        neighbors = [(t, role) for t, role, n in tags if role in ("up", "down")]
        target = [(t, role, n) for t, role, n in tags if role in ("on", "off")]
        groups = []
        for t, role, n in target:
            if (
                not groups
                or t - groups[-1][-1][0] > 180
                or any(groups[-1][-1][0] < s < t for s, _ in neighbors)
            ):
                groups.append([])
            groups[-1].append((t, role, n))
        for group in groups:
            core = [(t, role, n) for t, role, n in group if START <= t < END]
            if not core:
                continue
            on = sum(n for _, role, n in core if role == "on")
            off = sum(n for _, role, n in group if role == "off")
            # A bus with boardings just outside the clock boundary is not a zero-boarding visit.
            if not on and any(role == "on" for _, role, _ in group):
                continue
            minute_boards = Counter()
            for t, role, n in core:
                if role == "on":
                    minute_boards[t] += n
            visits[rid].append(
                (
                    max(t for t, _, _ in core),
                    on,
                    off,
                    "stop_tag",
                    group[0][0],
                    group[-1][0],
                    minute_boards,
                )
            )
        ids = [s["id"] for s in network()["city_route_stops"].get(rid, [])]
        idx = ids.index(TARGET) if TARGET in ids else 0
        if not (
            0 < idx < len(ids) - 1
            and ids.count(ids[idx - 1]) == ids.count(ids[idx + 1]) == 1
        ):
            continue
        for (left, r1), (right, r2) in pairwise(neighbors):
            if not (
                r1 == "up"
                and r2 == "down"
                and START <= left < right < END
                and right - left <= 480
            ):
                continue
            if any(left - 60 <= s <= right + 60 for s, _, _ in target):
                continue
            visits[rid].append(
                ((left + right) / 2, 0, 0, "bracketed_pass", left, right, {})
            )
    if sum(x[1] for vs in visits.values() for x in vs) != sum(
        r.passengers for r in rides
    ):
        raise ValueError("Card service slots disagree with boarding totals")
    return visits


def match_schedule(cards, planned):
    """One-to-one, order-preserving matching: most matches, then least clock error."""
    m, n = len(cards), len(planned)
    dp = [[(0, 0, ()) for _ in range(n + 1)] for _ in range(m + 1)]
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            best = max(dp[i - 1][j], dp[i][j - 1])
            error = abs(cards[i - 1][0] - planned[j - 1][0])
            if error <= 150:
                k, cost, pairs = dp[i - 1][j - 1]
                best = max(best, (k + 1, cost - error, pairs + ((i - 1, j - 1),)))
            dp[i][j] = best
    return dict(dp[m][n][2])


def opportunity_log(day, service):
    timetable, _ = supply(service)
    tags = card_visits(day)
    capacities = {
        r["route_id"]: r["passenger_capacity"] for r in network()["city_services"]
    }
    result = {}
    for rid in set(timetable) | set(tags):
        cards = sorted(tags.get(rid, []), key=lambda c: (c[0], c[4]))
        planned = timetable.get(rid, [])
        matched = match_schedule(cards, planned)
        events = []
        for i, (t, on, off, evidence, lo, hi, minutes) in enumerate(cards):
            sim = planned[matched[i]] if i in matched else None
            for sec, n in minutes.items():
                if sec < t:
                    events.append(
                        (
                            sec,
                            n,
                            0,
                            "boarding_in_progress",
                            lo,
                            hi,
                            None,
                            capacities.get(rid),
                            0,
                        )
                    )
            at_close = minutes.get(t, 0)
            events.append(
                (
                    t,
                    at_close,
                    off,
                    evidence,
                    lo,
                    hi,
                    sim,
                    capacities.get(rid),
                    on - at_close,
                )
            )
        for j, sim in enumerate(planned):
            if START <= sim[0] < END and j not in matched.values():
                events.append(
                    (
                        sim[0],
                        None,
                        None,
                        "schedule_only",
                        sim[0],
                        sim[0],
                        sim,
                        sim[1],
                        0,
                    )
                )
        result[rid] = sorted(events, key=lambda x: (x[0], x[3] == "schedule_only"))
    return result


def serve_route(rid, ready, events, threshold, release):
    """Serve a single eligible queue. Count residuals once after all indistinguishable departures."""
    cursor = 0
    line = deque()
    results = []
    boards = {}
    first_miss = {}
    waits = []
    door_intervals = [
        (e[4], e[5]) for e in events if e[3] == "stop_tag" and e[4] < e[5]
    ]
    for _, group in groupby(events, key=lambda e: int(e[0] // 60)):
        batch = list(group)
        traced = [e for e in batch if e[1] is not None]
        basis = traced or batch
        t = max(e[0] for e in basis)
        while cursor < len(ready) and ready[cursor] <= t:
            line.append(cursor)
            cursor += 1
        q = len(line)
        on = sum(e[1] for e in traced) if traced else None
        off = sum(e[2] for e in traced) if traced else None
        prior = sum(e[8] for e in traced)
        visit_boarded = (on + prior) if traced else None
        door_open = any(lo <= t < hi for lo, hi in door_intervals)
        sims = [e[6] for e in basis if e[6] is not None]
        free = sum(s[2] for s in sims)
        simulated_boards = sum(s[3] for s in sims)
        spare_known = len(sims) == len(basis)
        offered = on or 0
        reason = "observed_boarding" if on else "unresolved"
        candidate = False
        if door_open:
            reason = "boarding_in_progress"
        elif on is not None and q > on:
            if visit_boarded > 0 and all(
                e[3] != "unidentified_boarding" for e in traced
            ):
                candidate = True
                reason = "partial_boarding_possible_full"
            elif off:
                reason = "zero_boarding_after_alighting"
            elif any(e[3] == "bracketed_pass" for e in traced):
                reason = "zero_boarding_possible_full"
                candidate = True
            if candidate and spare_known and abs(visit_boarded - free) < 1e-6:
                reason = "modeled_capacity_exhausted"
        elif not traced and q > 0 and simulated_boards < 1e-8:
            # No route-card match: model evidence only, never a measured zero.
            reason = "simulated_zero_possible_full"
            candidate = True
        elif not q:
            reason = "no_eligible_queue"
        if release and candidate and spare_known:
            offered = max(offered, floor(free - prior + 1e-9))
        boarded = min(q, offered)
        if not release and on is not None and boarded != on:
            raise ValueError("Too few compatible arrivals at observed boarding")
        for _ in range(boarded):
            k = line.popleft()
            boards[k] = t
            waits.append(t - ready[k])
        if candidate:
            for k in line:
                first_miss.setdefault(k, t)
        support = "unverified"
        if candidate and spare_known:
            reference = visit_boarded if traced else simulated_boards
            if abs(free - reference) < 1e-6:
                support = "consistent_with_simulated_full_load"
            elif free > reference:
                support = "baseline_has_spare_space"
            else:
                support = "boardings_exceed_baseline_space"
        results.append(
            {
                "route": rid,
                "second": round(t, 2),
                "vehicle_opportunities": len(basis),
                "additional_schedule_only": len(batch) - len(basis),
                "evidence": "+".join(sorted({e[3] for e in basis})),
                "earliest": min(e[4] for e in basis),
                "latest": max(e[5] for e in basis),
                "card_board": on,
                "visit_card_boarded": visit_boarded,
                "card_alight": off,
                "model_free": round(free, 2) if spare_known else None,
                "model_board": round(simulated_boards, 2) if spare_known else None,
                "model_compatible_left": round(sims[0][5], 2)
                if spare_known and len(sims) == 1
                else None,
                "capacity_support": support,
                "queue_before": q,
                "board": boarded,
                "queue_left": len(line),
                "possible_capacity_residual": len(line) if candidate else 0,
                "large_queue": q >= threshold,
                "interpretation": reason,
            }
        )
    if line or cursor != len(ready):
        raise ValueError("Unserved eligible cohort after final recorded service")
    return results, waits, boards, first_miss


def queue_run(day, service="peak", threshold=5, wait_scale=1.0, release=False):
    """Reconstruction and an open-seat sensitivity share the same inferred arrivals."""
    rides = observed(day)[0]
    _, waits = supply(service)
    pooled = [v for items in waits.values() for v in items]
    if not pooled:
        raise ValueError("Missing simulated stop wait distribution")
    arrivals = defaultdict(list)
    rng = random.Random(
        int.from_bytes(hashlib.sha256((day + service).encode()).digest()[:8], "big")
    )
    drawn = {}
    for rid in {r.route for r in rides}:
        samples = sorted(waits.get(rid) or pooled)
        acc = []
        total = 0.0
        for val, mass in samples:
            total += mass
            acc.append(total)
        drawn[rid] = (samples, acc, total)
    for r in rides:
        samples, acc, total = drawn[r.route]
        for _ in range(int(r.passengers)):
            sec = samples[bisect_left(acc, rng.random() * total)][0]
            arrivals[r.route].append(r.board_sec - sec * wait_scale)
    results = []
    all_waits = []
    held_times = []
    board_times = {}
    for rid, events in sorted(opportunity_log(day, service).items()):
        rows, waits_at_stop, boards, misses = serve_route(
            rid, sorted(arrivals[rid]), events, threshold, release
        )
        results.extend(rows)
        all_waits.extend(waits_at_stop)
        board_times.update({(rid, k): t for k, t in boards.items()})
        held_times.extend(boards[k] - t for k, t in misses.items())
    if (
        len(all_waits) != sum(r.passengers for r in rides)
        or min(all_waits, default=0) < 0
    ):
        raise ValueError("Queue accounting mismatch")
    return (
        results,
        {
            "served": len(all_waits),
            "mean_wait_seconds": mean(all_waits),
            "median_wait_seconds": median(all_waits),
            "partial_visits": sum(
                e["visit_card_boarded"] is not None
                and e["visit_card_boarded"] > 0
                and e["possible_capacity_residual"] > 0
                for e in results
            ),
            "zero_tag_visits": sum(
                e["visit_card_boarded"] == 0 and e["possible_capacity_residual"] > 0
                for e in results
            ),
            "zero_schedule_visits": sum(
                e["card_board"] is None and e["possible_capacity_residual"] > 0
                for e in results
            ),
            "distinct_riders_held": len(held_times),
            "residual_encounters": sum(
                e["possible_capacity_residual"] for e in results
            ),
            "mean_after_first_pass_seconds": mean(held_times) if held_times else 0,
        },
        board_times,
    )


def write_log(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
