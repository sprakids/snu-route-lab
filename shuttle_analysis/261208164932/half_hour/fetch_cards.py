"""Cache the public T-data farecard files for the V13 temporal evaluation week."""
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
RAW = HERE.parents[1] / "tdata_campus_cards_2026-11-10/archives"
DAYS = tuple(f"202611{n}" for n in range(23, 28))
SOURCE_DAYS = ("20261122", *DAYS)  # Sunday service can extend into Monday after midnight.
INDEX = "https://t-data.seoul.go.kr/dataprovide/trafficdataviewfile.do?data_id=20006"


def fetch(job):
    day, filename, file_id = job
    path = RAW / filename
    url = "https://t-data.seoul.go.kr/dataprovide/download.do?id=" + file_id
    if not path.exists():
        for attempt in range(3):
            try:
                with tempfile.NamedTemporaryFile(dir=RAW, suffix=".part", delete=False) as tmp:
                    partial = Path(tmp.name)
                    with urlopen(Request(url, headers={"Referer": INDEX}), timeout=120) as response:
                        shutil.copyfileobj(response, tmp, length=2**20)
                        length = response.headers.get("Content-Length")
                        if length and tmp.tell() != int(length):
                            raise IOError("Incomplete archive")
                with ZipFile(partial) as z:
                    z.getinfo("VW_KSCC_DX_CARD.csv")
                os.replace(partial, path)
                break
            except Exception:
                partial.unlink(missing_ok=True)
                if attempt == 2:
                    raise
                time.sleep(2**attempt)
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    print(day, filename, path.stat().st_size, flush=True)
    return dict(day=day, file=filename, bytes=path.stat().st_size, sha256=digest, url=url)


if __name__ == "__main__":
    with urlopen(INDEX, timeout=30) as response:
        html = response.read().decode("utf8")
    catalog = re.findall(r'<option\s+value="(\d+)">\s*(TAIMS_[\d_]+\.zip)\s*</option>', html)
    jobs = [(d, name, key) for d in SOURCE_DAYS for key, name in catalog if name.endswith("_" + d + ".zip")]
    assert [d for d, _, _ in jobs] == list(SOURCE_DAYS)
    with ThreadPoolExecutor(max_workers=2) as executor:
        sources = list(executor.map(fetch, jobs))
    (HERE / "sources.json").write_text(json.dumps(sources, indent=2), encoding="utf8")
