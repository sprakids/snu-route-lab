"""Evaluate held-out service dates with each forecast's actual input publication cutoff."""
import csv
import gzip
import json
from collections import Counter, defaultdict
from math import isfinite

from model import HERE, network_data, observations, predict, sections, write_table


def main():
    history, measured = observations()
    edges = sections()
    score_days = ("20261123","20261124","20261125","20261126","20261127")
    sums = defaultdict(lambda: [0,0.,0.,0.])
    comparable = defaultdict(set)
    coverage = Counter()
    wide = defaultdict(lambda: [0,0.,0.])
    output = []
    for day in score_days:
        for service in ("regular","peak"):
            rows = predict(day,service)
            for key,row in rows.items():
                assert not row["last_input_release"] or row["last_input_release"] < day
                obs = measured.get((day,key))
                nums = [row[k] for k in ("model_only","historical_per_pass","estimated_per_pass")]
                if obs and 12 <= key[2] <= 22:
                    coverage[service,"observable"] += 1
                    if nums[2] is not None:
                        coverage[service,"predicted"] += 1
                    if nums[2] is not None and nums[0] is not None:
                        vs=wide[service]
                        vs[0]+=1
                        vs[1]+=abs(nums[0]-obs.load/obs.runs)
                        vs[2]+=abs(nums[2]-obs.load/obs.runs)
                if obs is None or None in nums or not 12 <= key[2] <= 22:
                    continue
                actual = obs.load/obs.runs
                assert all(isfinite(n) and n >= 0 for n in nums)
                rid = key[0]
                zone = "gate" if row["scope"] == "gate" else "campus_and_access"
                groups=[(service,"all","all"),(service,zone,"all"),(service,zone,rid),(service,day,"all")]
                if zone=="campus_and_access":
                    groups.append((service,edges[key[:2]]["kind"],"all"))
                for group in groups:
                    values = sums[group]
                    values[0] += 1
                    for i,n in enumerate(nums,1):
                        values[i] += abs(actual-n)
                comparable[service].add(key[:2])
                output.append((day,service,*key,obs.load,obs.runs,*nums))
    report = [dict(service=s,scope=z,route=r,cells=n,base_mae=a/n,history_mae=b/n,new_mae=c/n)
              for (s,z,r),(n,a,b,c) in sorted(sums.items())]
    write_table(HERE/"metrics.csv",report)
    with gzip.open(HERE/"scored.csv.gz","wt",encoding="utf8",newline="") as out:
        w=csv.writer(out)
        w.writerow(["day","service","route","sequence","hour","load","runs","model_only","history","new"])
        w.writerows(output)
    covered = {key[:2] for _,key in measured}
    assert covered == set(edges), sorted(set(edges)-covered)
    with (HERE/"card_passages.csv").open(encoding="utf8") as f:
        tags = list(csv.DictReader(f))
    assert all(int(r["confirmed_outgoing"])==int(r["confirmed_board_still_on"])+int(r["confirmed_through"])
               and int(r["board"])>=int(r["confirmed_board_still_on"]) for r in tags)
    assert {r["route"] for r in tags} == {r for r,_ in edges}
    _, capacities=network_data()
    cap_check = Counter(r["route"] for r in tags if int(r["confirmed_outgoing"]) > capacities[r["route"]])
    peaks = []
    for key,edge in edges.items():
        if edge["scope"] != "campus":
            continue
        obs = [measured[d,(*key,17)] for d in score_days if (d,(*key,17)) in measured]
        visits = sum(o.runs for o in obs)
        if len(obs) == 5 and visits >= 15:
            mass = sum(o.load for o in obs)
            peaks.append(dict(**edge,days=len(obs),hour=17,runs=visits,load=mass,mean_per_pass=mass/visits))
    write_table(HERE/"observed_17h.csv",sorted(peaks,key=lambda r:(r["route"],-r["mean_per_pass"])))
    saved = dict(observed_section_hours=len(measured), reference_days=len({d for d,_ in measured}), edges=len(edges),
                 sections_scored={s:len(v) for s,v in comparable.items()}, tags=len(tags),
                 tag_sections=len({(r["route"],r["sequence"]) for r in tags}), holdout=score_days,
                 split="same-day records and same-day releases excluded", schedules_on_same_observations=2,
                 score_coverage={"/".join(k):v for k,v in coverage.items()},
                 all_comparable={s:dict(cells=n,base_mae=a/n,new_mae=b/n) for s,(n,a,b) in wide.items()},
                 card_passages_above_assumed_capacity=cap_check)
    (HERE/"validation.json").write_text(json.dumps(saved,indent=2),encoding="utf8")
    print(saved)
    for row in report:
        if row["route"]=="all" and row["scope"] in ("campus_and_access","gate","all"):
            print(row)


if __name__ == "__main__":
    main()
