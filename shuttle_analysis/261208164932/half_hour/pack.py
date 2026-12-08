"""Cross-check the detailed score, prepare typed workbook inputs and the CSV download."""
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from fetch_cards import HERE

RESULT = HERE / "결과"
DELIVERY = HERE.parents[2] / "outputs/01a1a1e8-54cf-7243-9ad9-0a31e6f31a06"
TEMP = Path(sys.argv[1])
summary = json.loads((HERE / "summary.json").read_bytes())


def rows(name):
    with (RESULT / name).open(encoding="utf-8-sig",newline="") as f:
        yield from csv.DictReader(f)


def numeric(text):
    return float(text) if text else None


def metric(value):
    return float(value)/100 if value != "" else None


checks = defaultdict(lambda: [0,0,0.0,0.0])
count = 0
for r in rows("날짜별_30분_상세.csv"):
    count += 1
    n = int(r["태그방문수"])
    if n and r["V13_명대"]:
        ncell = checks[r["배차"]]
        truth = int(r["카드확인차내합"])/n
        ncell[0] += 1
        ncell[1] += n
        ncell[2] += abs(float(r["V13_명대"])-truth)
        ncell[3] += truth
assert count == 143*48*5*2
for label, (cells,n,absolute,actual) in checks.items():
    tag = "peak" if label == "피크 배차" else "regular"
    macro = summary["card"][tag+"/전일"]
    assert [cells,n] == [macro[0],macro[2]]
    assert abs(100*absolute/actual-macro[7]) < 1e-4
old = list(csv.DictReader((HERE.parent/"overall_error_rate.csv").open(encoding="utf-8-sig")))
for k, metrics in summary["official_hour"].items():
    mode, period = k.split("/")
    row, = [r for r in old if r["dispatch"]==mode and r["hours_kst_end_exclusive"]==("00-24" if period=="전일" else "12-23")
            and r["model"]=="new" and r["sample"]=="all_scored" and r["group"]=="all"]
    assert int(row["n"]) == metrics[0] and abs(float(row["wape_pct"])-metrics[-1])<0.00001

matrix, segments, station_rows, times = {}, {}, [], []
for r in rows("정류장별_30분_오차율.csv"):
    k = r["배차"],r["승강장"],r["승강장ID"]
    matrix.setdefault(k,[]).append(metric(r["카드기준_WAPE_pct"]))
    station_rows.append([*k,r["30분구간"],int(r["관측일수"]),int(r["비교한_태그방문수"]),
                         int(r["평가한_날짜노선구간30분_칸"]),numeric(r["칸평균_카드확인_명대"]),
                         numeric(r["칸평균_V13_명대"]),numeric(r["MAE_명대"]),metric(r["카드기준_WAPE_pct"]),
                         {"비교":"비교 가능","출발구간없음":"도착점만 포함","태그표본없음":"태그 표본 없음",
                          "예측없음":"예측 없음","카드확인평균0_백분율미정":"카드 확인 인원 0"}[r["상태"]]])
for r in rows("노선방향별_30분_오차율.csv"):
    k = r["배차"],r["노선"],int(r["정류장순번"]),r["출발승강장"],r["출발승강장ID"],r["다음승강장"],r["다음승강장ID"]
    segments.setdefault(k,[]).append(metric(r["카드기준_WAPE_pct"]))
for r in rows("시간대별_전체.csv"):
    times.append([r["배차"],r["30분구간"],int(r["평가한_날짜노선구간30분_칸"]),int(r["비교한_태그방문수"]),
                  numeric(r["칸평균_카드확인_명대"]),numeric(r["칸평균_V13_명대"]),numeric(r["MAE_명대"]),metric(r["카드기준_WAPE_pct"])])
assert len(matrix)==104 and len(segments)==286 and all(len(v)==48 for values in (matrix,segments) for v in values.values())
typed = dict(summary=summary, stations=[[*k,*v] for k,v in matrix.items()],edges=[[*k,*v] for k,v in segments.items()],
             detail=station_rows,times=times)
TEMP.mkdir(exist_ok=True,parents=True)
(TEMP/"input.json").write_text(json.dumps(typed,ensure_ascii=False,allow_nan=False),encoding="utf8")
DELIVERY.mkdir(exist_ok=True,parents=True)
with ZipFile(DELIVERY/"V13_30분_상세자료.zip","w",compression=ZIP_DEFLATED,compresslevel=6) as z:
    for path in sorted(RESULT.glob("*.csv")):
        z.write(path,path.name)
    for name in ("읽는법.md","quality.json","sources.json","summary.json"):
        z.write(HERE/name,name)
print("Reconciled 68,640 half-hour rows and four published hourly benchmarks.")
