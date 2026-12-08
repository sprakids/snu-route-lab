"""Check publicly served forecasts and the replay/feed contracts shared with V12."""
import gzip
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

from export import OUT, PUBLIC, RELEASE, REPLAY

origin = sys.argv[1].rstrip("/")
assets = {"/": PUBLIC / "index.html", "/city.html": PUBLIC / "city.html",
          "/V13": OUT / "index.html", "/model-guide": OUT / "guide.html",
          "/v11.html": PUBLIC / "v11.html", "/V12": PUBLIC / REPLAY / "index.html",
          "/routing-model/latest.json": PUBLIC / "routing-model/latest.json",
          f"/{REPLAY}/routing-feed.json": PUBLIC / REPLAY / "routing-feed.json"}
for path in OUT.rglob("*"):
    if path.is_file():
        assets[f"/{RELEASE}/{path.relative_to(OUT).as_posix()}"] = path
for path in (PUBLIC / REPLAY / "viewer-data").glob("*.json.gz"):
    assets[f"/{REPLAY}/viewer-data/{path.stem}"] = path


def check(item):
    url, expected = item
    expected_bytes = expected.read_bytes()
    if expected.suffix == ".gz":
        expected_bytes = gzip.decompress(expected_bytes)
    request = Request(origin + url, headers={"Accept-Encoding": "gzip", "User-Agent": "SNU-Route-Lab-release-check"})
    with urlopen(request, timeout=50) as response:
        data = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            data = gzip.decompress(data)
    if data != expected_bytes:
        raise RuntimeError(f"Deployment content differs at {url}")
    return url, hashlib.sha256(data).hexdigest()


with ThreadPoolExecutor(max_workers=4) as executor:
    hashes = dict(executor.map(check, assets.items()))
print(f"{len(hashes)} public resources match, including the V12 routing feed and all weekday replays.")
if len(sys.argv) > 2:
    Path(sys.argv[2]).write_text(json.dumps(dict(origin=origin, release=RELEASE, sha256=hashes),
                                            ensure_ascii=False, indent=2) + "\n", encoding="utf8")
