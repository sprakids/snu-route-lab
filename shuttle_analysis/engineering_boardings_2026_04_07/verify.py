"""Check the published files using Python's standard library: python verify.py."""
import csv
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ROUTES = {"21292": ("5511", "5516"), "21290": ("5511", "5516", "관악02-1"), "21273": ("5511", "5513", "5516")}
RECOVERED = {"20260516", "20260616", "20260701"}
DAYS = {(date(2026, 4, 1) + timedelta(days=i)).strftime("%Y%m%d") for i in range(122)}
MONTHS = {d[:6] for d in DAYS}
HOURS = [f"{h:02}시" for h in range(24)]

def indexed(file, *fields):
    with (ROOT / file).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    result = {tuple(row[field] for field in fields): row for row in rows}
    assert len(rows) == len(result), f"Duplicate key in {file}"
    return result

def main():
    hours = indexed("hourly-boardings.csv", "날짜", "ARS", "노선")
    daily = indexed("daily-route-counts.csv", "날짜", "ARS", "노선")
    summary = indexed("daily.csv", "날짜", "ARS")
    monthly = indexed("monthly-hourly-counts.csv", "연월", "ARS", "노선", "시작시각")
    assert set(hours) == set(daily) == {(d,s,r) for d in DAYS for s,rs in ROUTES.items() for r in rs}
    assert set(summary) == {(d,s) for d in DAYS for s in ROUTES}
    assert set(monthly) == {(m,s,r,f"{h:02}:00") for m in MONTHS for s,rs in ROUTES.items() for r in rs for h in range(24)}
    source_month_board, source_month_alight, expected_alight = Counter(), Counter(), Counter()
    stop_hour = Counter()
    for key, row in hours.items():
        d,s,r = key
        counts = [int(row[h]) for h in HOURS]
        assert min(counts) >= 0 and sum(counts) == int(daily[key]["종일승차"]), key
        assert row["자료구분"] == ("월합계 차감 복원" if d in RECOVERED else "서울시 시간별 집계"), key
        expected_alight[d[:6],s,r] += int(daily[key]["종일하차"])
        for h,n in enumerate(counts):
            source_month_board[d[:6],s,r,f"{h:02}:00"] += n
            stop_hour[d,s,h] += n
    for key,row in monthly.items():
        assert int(row["승차"]) == source_month_board[key], key
        source_month_alight[key[:3]] += int(row["하차"])
    assert source_month_alight == expected_alight
    for (d,s), row in summary.items():
        for label, start, end in (("15시부터17시",15,17),("17시",17,18),("18시",18,19),("17시부터19시",17,19),("19시부터21시",19,21)):
            assert int(row[label]) == sum(stop_hour[d,s,h] for h in range(start,end)), (d,s,label)
    sample = indexed("thursday-card-sample.csv", "날짜", "ARS", "노선")
    assert set(sample) == {key for key in hours if key[0] in {"20260409","20260416","20260507","20260514"}}
    for key,row in sample.items():
        board = int(row["17시부터19시_승차"])
        assert board == int(hours[key]["17시"]) + int(hours[key]["18시"]), key
        assert 0 <= int(row["서울대입구역2번출구_직접하차"]) <= board, key
    total_board = sum(source_month_board.values())
    total_alight = sum(source_month_alight.values())
    assert (total_board,total_alight) == (133603,103056)
    print(f"OK: {len(DAYS)} days, {len(summary)} platform-days, {len(hours)} platform-route-days, "
          f"{len(monthly)} monthly hour checks; boardings={total_board}, alightings={total_alight}.")

if __name__ == "__main__":
    main()
