"""Evaluate the frozen V13 rule at the information cutoff for each historical date."""
import csv
import gzip
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from fetch_cards import DAYS, HERE

sys.path.insert(0, str(HERE.parent))
from model import observations, predict, sections

OUT = HERE / "결과"
SERVICES = {"peak":"피크 배차", "regular":"기준 배차"}
ROUTES = json.loads((HERE.parents[1] / "simulation_viewer_2026-11-07/deployment/map_V261125170855/public/V261208164932/release.json").read_bytes())["routes"]
WEEK = dict(zip(DAYS, ("월","화","수","목","금"), strict=True))


def slot_name(slot):
    start, end = 30*slot, 30*(slot+1)
    return f"{start//60:02}:{start%60:02}–{end//60:02}:{end%60:02}"


def val(n):
    return "" if n is None else round(n,5)


@dataclass
class Errors:
    n: int = 0
    visits: int = 0
    confirmed: int = 0
    actual: float = 0
    forecasts: float = 0
    error: float = 0
    dates: set = field(default_factory=set)

    def add(self,day,visits,confirmed,pred):
        actual = confirmed/visits
        self.visits += visits
        self.confirmed += confirmed
        self.n += 1
        self.dates.add(day)
        self.actual += actual
        self.forecasts += pred
        self.error += abs(actual-pred)

    def wape(self):
        return 100*self.error/self.actual if self.actual else None

    def fields(self):
        return [self.n,len(self.dates),self.visits,self.confirmed,
                val(self.actual/self.n if self.n else None),val(self.forecasts/self.n if self.n else None),
                val(self.error/self.n if self.n else None),val(self.wape())]


def writer(path, header):
    f = path.open("w",encoding="utf-8-sig",newline="")
    w = csv.writer(f)
    w.writerow(header)
    return f,w


def main():
    OUT.mkdir(exist_ok=True)
    registry = sections()
    stops = {e["dest"]:e["end"] for e in registry.values()}
    stops.update({e["origin"]:e["start"] for e in registry.values()})
    origins = {e["origin"] for e in registry.values()}
    service_headers = ["평가한_날짜노선구간30분_칸","관측일수","비교한_태그방문수","확인차내인원합",
                       "칸평균_카드확인_명대","칸평균_V13_명대","MAE_명대","카드기준_WAPE_pct"]
    with (HERE / "card_bins.csv").open() as f:
        ref = {}
        for r in csv.DictReader(f):
            key = (r["day"],r["route"],int(r["sequence"]),int(r["slot"]))
            assert key not in ref and key[0] in DAYS and key[1:3] in registry and 0 <= key[3] < 48
            ref[key] = int(r["tagged_visits"]),int(r["confirmed_load"])
            assert ref[key][0] > 0 and ref[key][1] >= 0
    _,official = observations()
    per_stop, per_edge, per_time, total = (defaultdict(Errors) for _ in range(4))
    card_coverage = defaultdict(lambda:[0,0])  # all observed cells and visits, including missing predictions
    official_scores, diagnostic, agreement = defaultdict(Errors), defaultdict(Errors), defaultdict(Errors)
    tally = Counter()
    ids = ["날짜","요일","배차","노선","노선ID","정류장순번","출발승강장ID","출발승강장","다음승강장ID","다음승강장"]
    f30,w30 = writer(OUT/"날짜별_30분_상세.csv",ids+["30분구간","태그방문수","카드확인차내합","카드확인_명대","V13_명대",
                        "편향_예측빼기카드_명대","절대오차_명대","절대백분율오차_pct","상태","해당1시간_운행수와인원합_모두일치"])
    fh,wh = writer(OUT/"공식실적_1시간_교차검산.csv",ids+["시_KST","공식운행수","공식재차합","공식_명대","V13_명대",
                    "공식기준_절대오차_명대","공식기준_절대백분율오차_pct","태그방문수","카드확인차내합","시간합_모두일치"])
    for d in DAYS:
        for mode,label in SERVICES.items():
            forecasts = predict(d,mode)
            for (rid,seq),e in registry.items():
                common = [d,WEEK[d],label,ROUTES[rid],rid,seq,e["origin"],e["start"],e["dest"],e["end"]]
                for h in range(24):
                    key = rid,seq,h
                    row = forecasts[key]
                    assert row["last_input_release"] is None or row["last_input_release"] < d
                    pred = row["estimated_per_pass"]
                    obs = official.get((d,key))
                    sub = [ref.get((d,rid,seq,2*h+s),(0,0)) for s in (0,1)]
                    n, mass = (sum(k) for k in zip(*sub,strict=True))
                    a = obs.load/obs.runs if obs else None
                    comparable = a is not None and pred is not None
                    matches = bool(obs and n and n == obs.runs and mass == obs.load)
                    if comparable:
                        official_scores[mode,"전일"].add(d,obs.runs,obs.load,pred)
                        if 12 <= h < 23:
                            official_scores[mode,"12–23"].add(d,obs.runs,obs.load,pred)
                    if obs and n:
                        diagnostic[mode].add(d,obs.runs,obs.load,mass/n)
                    wh.writerow(common + [h,obs.runs if obs else "",obs.load if obs else "",val(a),val(pred),
                                 val(abs(pred-a) if comparable else None),
                                 val(100*abs(pred-a)/a if comparable and a>0 else None),n,mass if n else "",int(matches) if obs and n else ""])
                    for i,(visits,m) in enumerate(sub):
                        slot = 2*h+i
                        actual = m/visits if visits else None
                        bias = None
                        if visits:
                            hit = card_coverage[mode,e["origin"],slot]
                            hit[0] += 1
                            hit[1] += visits
                        if visits and pred is not None:
                            bias = pred-actual
                            for grp in (per_stop[mode,e["origin"],slot],per_edge[mode,rid,seq,slot],
                                        per_time[mode,slot],total[mode,"전일"]):
                                grp.add(d,visits,m,pred)
                            if 12<=h<23:
                                total[mode,"12–23"].add(d,visits,m,pred)
                            if matches:
                                agreement[mode].add(d,visits,m,pred)
                            status = "비교" if m else "카드확인평균0_백분율미정"
                        elif not visits:
                            status = "태그표본없음" if pred is not None else "태그표본과예측없음"
                        else:
                            status = "예측없음"
                        tally[mode,status] += 1
                        w30.writerow(common + [slot_name(slot),visits,m if visits else "",val(actual),val(pred),val(bias),
                                    val(abs(bias) if bias is not None else None),
                                    val(100*abs(bias)/actual if bias is not None and actual else None),status,int(matches) if obs and n else ""])
    f30.close()
    fh.close()
    with_headers=["배차","승강장ID","승강장","30분구간"]
    f,w = writer(OUT/"정류장별_30분_오차율.csv",with_headers + service_headers+["가능한_날짜노선구간_칸","예측유무무관_관측칸","예측유무무관_태그방문수","상태"])
    f2,w2 = writer(OUT/"노선방향별_30분_오차율.csv",["배차","노선","노선ID","정류장순번","출발승강장ID","출발승강장","다음승강장ID","다음승강장","30분구간"]+service_headers)
    num_edges = Counter(e["origin"] for e in registry.values())
    for mode,label in SERVICES.items():
        fp,wp = writer(OUT/(label.replace(" ","")+"_정류장시간표.csv"),["승강장ID","승강장",*[slot_name(x)+" (%)" for x in range(48)]])
        for stop,name in sorted(stops.items(),key=lambda item:(item[1],item[0])):
            pivot = []
            for slot in range(48):
                group = per_stop[mode,stop,slot]
                seen,visits = card_coverage[mode,stop,slot]
                status = ("출발구간없음" if stop not in origins else "태그표본없음" if not seen else
                          "예측없음" if not group.n else "카드확인평균0_백분율미정" if not group.actual else "비교")
                w.writerow([label,stop,name,slot_name(slot),*group.fields(),num_edges[stop]*len(DAYS),seen,visits,status])
                pivot.append(val(group.wape()))
            wp.writerow([stop,name,*pivot])
        fp.close()
        for (rid,seq), e in registry.items():
            for slot in range(48):
                w2.writerow([label,ROUTES[rid],rid,seq,e["origin"],e["start"],e["dest"],e["end"],slot_name(slot),
                             *per_edge[mode,rid,seq,slot].fields()])
    f.close()
    f2.close()
    f,w = writer(OUT/"시간대별_전체.csv",["배차","30분구간",*service_headers])
    for mode,label in SERVICES.items():
        for slot in range(48):
            w.writerow([label,slot_name(slot),*per_time[mode,slot].fields()])
    f.close()
    for mode in SERVICES:
        assert sum(v.n for k,v in per_stop.items() if k[0]==mode) == total[mode,"전일"].n
        assert sum(v.visits for k,v in per_edge.items() if k[0]==mode) == total[mode,"전일"].visits
        assert sum(v for k,v in tally.items() if k[0]==mode) == len(DAYS)*143*48
    summary = dict(dates=DAYS,physical_stops=len(stops),outgoing_stops=len(origins),edges=len(registry),
                   tagged_cells=len(ref),tagged_visits=sum(n for n,_ in ref.values()),headers=service_headers,
                   coverage={s:dict(station_slots=sum(v.wape() is not None for (m,_,_),v in per_stop.items() if m==s),
                                    edge_slots=sum(v.wape() is not None for (m,_,_,_),v in per_edge.items() if m==s),
                                    stops_with_pct=len({stop for (m,stop,_),v in per_stop.items() if m==s and v.wape() is not None}),
                                    slot_pct=sum(per_time[s,i].wape() is not None for i in range(48)),
                                    status={k2:n for (k1,k2),n in tally.items() if k1==s}) for s in SERVICES},
                   card={f"{s}/{t}":v.fields() for (s,t),v in total.items()},
                   official_hour={f"{s}/{t}":v.fields() for (s,t),v in official_scores.items()},
                   hourly_matched_subset={s:agreement[s].fields() for s in SERVICES},
                   card_vs_official_hour={s:v.fields() for s,v in diagnostic.items()})
    (HERE/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps(summary,ensure_ascii=False),flush=True)


if __name__ == "__main__":
    main()
