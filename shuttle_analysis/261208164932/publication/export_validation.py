"""Publish aggregate half-hour validation, without card-level records."""
import csv
import json
from collections import defaultdict
from dataclasses import dataclass, field
from zipfile import ZIP_DEFLATED, ZipFile

from export import HERE, OUT, RELEASE

SOURCE = HERE.parent / "half_hour"
DAY_NAMES = ("mon", "tue", "wed", "thu", "fri")
SERVICES = {"피크 배차": "peak", "기준 배차": "regular"}


def rows(name):
    with (SOURCE / "결과" / name).open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def slot(row):
    hour, minute = map(int, row["30분구간"][:5].split(":"))
    return hour * 2 + minute // 30


@dataclass
class Group:
    visits: int = 0
    seen: int = 0
    observed: float = 0
    forecast: float = 0
    absolute: float = 0
    count: int = 0
    days: set = field(default_factory=set)

    def add(self, row):
        visits = int(row["태그방문수"])
        self.seen += visits
        if visits and row["V13_명대"]:
            actual = int(row["카드확인차내합"]) / visits
            pred = float(row["V13_명대"])
            self.visits += visits
            self.count += 1
            self.days.add(row["날짜"])
            self.observed += actual
            self.forecast += pred
            self.absolute += abs(actual - pred)

    def values(self):
        if not self.count:
            return "noForecast" if self.seen else "noTags"
        return [round(value / self.count, 5) for value in (self.observed, self.forecast, self.absolute)] + [
            round(100 * self.absolute / self.observed, 5) if self.observed else None, self.visits, len(self.days)]


def export_validation():
    summary = json.loads((SOURCE / "summary.json").read_bytes())
    weekdays = dict(zip(summary["dates"], DAY_NAMES, strict=True))
    registry = json.loads((OUT / "release.json").read_bytes())
    edges = {f"{e['route']}/{e['sequence']}": e for e in registry["edges"]}
    stops = {e["dest"] for e in edges.values()} | {e["origin"] for e in edges.values()}
    origins = {e["origin"] for e in edges.values()}
    def matrix(keys):
        return {k: [None] * 48 for k in keys}
    def case():
        return {"stops": matrix(sorted(stops)), "edges": matrix(edges)}
    cases = {(s, day): case() for s in SERVICES.values() for day in (*DAY_NAMES, "week")}
    daily = defaultdict(Group)
    for row in rows("날짜별_30분_상세.csv"):
        service, day = SERVICES[row["배차"]], weekdays[row["날짜"]]
        direction = row["노선ID"] + "/" + row["정류장순번"]
        origin, half = row["출발승강장ID"], slot(row)
        assert edges[direction]["origin"] == origin and edges[direction]["dest"] == row["다음승강장ID"]
        group = Group()
        group.add(row)
        cases[service, day]["edges"][direction][half] = group.values()
        daily[service,day,origin,half].add(row)
    for (service,day,origin,half), group in daily.items():
        cases[service,day]["stops"][origin][half] = group.values()

    keys = ["칸평균_카드확인_명대","칸평균_V13_명대","MAE_명대","카드기준_WAPE_pct"]
    for name, kind in (("정류장별","stops"), ("노선방향별","edges")):
        for row in rows(name + "_30분_오차율.csv"):
            s, half = SERVICES[row["배차"]], slot(row)
            k = row["승강장ID"] if kind == "stops" else row["노선ID"] + "/" + row["정류장순번"]
            values = [cases[s,d][kind][k][half] for d in DAY_NAMES]
            visits = int(row["비교한_태그방문수"])
            assert visits == sum(v[4] for v in values if isinstance(v,list))
            if visits:
                result = [float(row[key]) if row[key] else None for key in keys] + [visits,int(row["관측일수"])]
            elif kind == "stops" and k not in origins:
                result = "noSection"
            else:
                result = "noForecast" if "noForecast" in values else "noTags"
            cases[s,"week"][kind][k][half] = result
    target = OUT / "validation"
    target.mkdir(exist_ok=True)
    for (service, day), data in cases.items():
        for stop in stops - origins:
            data["stops"][stop] = ["noSection"] * 48
        for group in data.values():
            assert all(len(cells) == 48 and None not in cells for cells in group.values())
        if day == "week":
            assert sum(isinstance(v,list) and v[3] is not None for cells in data["stops"].values() for v in cells) == summary["coverage"][service]["station_slots"]
        key = service + "-" + day
        content = dict(release=RELEASE, case=key, **data)
        (target / (key + ".json")).write_text(json.dumps(content,ensure_ascii=False,allow_nan=False,separators=(",",":")),encoding="utf8")
    with ZipFile(target / "tables.zip", "w", compression=ZIP_DEFLATED) as archive:
        for path in sorted((SOURCE / "결과").glob("*.csv")):
            archive.write(path, path.name)
        archive.write(SOURCE / "읽는법.md", "읽는법.md")
        archive.write(SOURCE / "sources.json", "sources.json")
    print(f"{len(cases)} validation files · {len(stops)} stops · {len(edges)} directed sections · 48 half-hours")


if __name__ == "__main__":
    export_validation()
