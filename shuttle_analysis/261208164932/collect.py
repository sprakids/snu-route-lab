"""Extract the engineering stop's published hourly counts and actual publication dates."""
import csv
import gzip
import hashlib
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import ZipFile

from campus import HERE, match_edge, sections
SOURCES = {
    "OA-21218": ("load", "출발_정류장_ID", "재차인원합_"),
    "OA-21219": ("board", "정류장_ID", "승차_승객_수_"),
    "OA-21220": ("runs", "정류장_ID", "버스운행횟수_"),
}
DOWNLOAD = "https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?&useCache=false"


def catalogue(dataset):
    url = f"https://data.seoul.go.kr/dataList/{dataset}/S/1/datasetView.do"
    with urlopen(url, timeout=45) as f:
        html = f.read().decode("utf8")
    jobs = []
    for tr in re.findall(r"<tr\b[^>]*>.*?</tr>", html, re.I | re.S):
        name = re.search(r'title="(tpss_[^"]+\.zip)"', tr, re.I)
        seq = re.search(r"downloadFile\('(\d+)'\)", tr)
        posted = re.search(r">\s*(\d{4}\.\d\d\.\d\d)\.\s*<", tr)
        if not (name and seq and posted):
            continue
        # September and weekly releases from October 19 onward have disjoint service dates.
        filename = name[1]
        if filename.endswith("202609.zip") or re.search(r"_2026\.(10\.(19|26)|11\.\d\d|12\.\d\d)-", filename):
            jobs.append((dataset, url, filename, seq[1], posted[1].replace(".", "")))
    if not jobs:
        raise ValueError(f"Missing dated files for {dataset}")
    return jobs


def extract(job):
    dataset, url, name, seq, published = job
    metric, stop_field, prefix = SOURCES[dataset]
    body = urlencode(dict(infId=dataset, seqNo="", seq=seq, infSeq="3")).encode()
    with urlopen(Request(DOWNLOAD, data=body, headers={"Referer": url, "User-Agent": "Mozilla/5.0"}), timeout=120) as f:
        raw = f.read()
    rows = []
    edges = sections()
    origins = {(r, e["origin"]) for (r,_),e in edges.items()}
    needle = re.compile(b"|".join(r.encode() for r in sorted({r for r, _ in edges})))
    with ZipFile(io.BytesIO(raw)) as z:
        for member in z.namelist():
            if not member.lower().endswith(".csv"):
                continue
            with z.open(member) as f:
                header = f.readline()
                try:
                    fields = header.decode("utf-8-sig")
                    encoding = "utf-8"
                except UnicodeDecodeError:
                    fields = header.decode("cp949")
                    encoding = "cp949"
                delim = max((",", "|", "\t"), key=fields.count)
                selected = (b.decode(encoding) for b in f if needle.search(b))
                rdr = csv.DictReader(selected, fieldnames=next(csv.reader([fields], delimiter=delim)), delimiter=delim)
                for row in rdr:
                    rid = row["노선_ID"]
                    origin = row[stop_field]
                    sequence = int(row["정류장_순서"])
                    if (rid,origin) not in origins:
                        continue
                    edge = None
                    if metric == "load":
                        edge = match_edge(rid, sequence, origin, row["도착_정류장_ID"])
                        if edge is None:
                            continue
                    for hour in range(24):
                        field = f"{prefix}{hour}시"
                        if field not in row:
                            field = f"{prefix}{hour:02d}시"
                        value = row[field].strip()
                        rows.append(((row["기준_날짜"], rid, sequence, origin, hour), metric,
                                     int(value) if value else None, published, edge and edge["sequence"]))
    if not rows:
        raise ValueError(f"No matching section in {name}")
    receipt = dict(dataset=dataset, url=url, archive=name, seq=seq, published=published,
                   sha256=hashlib.sha256(raw).hexdigest(), cells=len(rows))
    return rows, receipt


def collect():
    jobs = [job for dataset in SOURCES for job in catalogue(dataset)]
    dates, receipts = {}, []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for values, receipt in pool.map(extract, jobs):
            receipts.append(receipt)
            for key, metric, count, posted, canonical in values:
                cell = dates.setdefault(key, {})
                if metric in cell or (count is not None and count < 0):
                    raise ValueError((key, metric))
                cell[metric] = count
                cell[metric + "_published"] = posted
                if canonical is not None:
                    cell["sequence"] = canonical
    fp = HERE / "campus_hours.csv.gz"
    with gzip.open(fp.with_suffix(".tmp"), "wt", encoding="utf-8", newline="") as out:
        fields = ["day", "route", "sequence", "source_sequence", "hour", "load", "runs", "board",
                  "load_published", "runs_published", "board_published"]
        w = csv.DictWriter(out, fieldnames=fields)
        w.writeheader()
        for (day,rid,seq,_,hour), values in sorted(dates.items()):
            if "sequence" in values:
                w.writerow(dict(day=day,route=rid,source_sequence=seq,hour=hour,**values))
    fp.with_suffix(".tmp").replace(fp)
    (HERE / "sources.json").write_text(json.dumps(receipts, indent=2), encoding="utf-8")
    print(f"{len(receipts)} archives, {len(dates)} section-hour cells")


if __name__ == "__main__":
    collect()
