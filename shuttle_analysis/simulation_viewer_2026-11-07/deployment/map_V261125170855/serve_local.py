"""Serve the official V13 map, its V12 replay and companion data from a local checkout."""
import argparse
import json
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlunsplit


SITE = Path(__file__).resolve().parent
PUBLIC = SITE / "public"
COMPANION = SITE.parent / "supply_data_261110162302_163344" / "public"
CONFIG = json.loads((SITE / "vercel.json").read_bytes())


def match_route(template, path):
    pattern = re.sub(r":(\w+)", r"(?P<\1>[^/]+)", re.escape(template))
    return re.fullmatch(pattern, path)


class MapHandler(SimpleHTTPRequestHandler):
    def send_head(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        for rule in CONFIG["redirects"]:
            if rule["source"] == url.path and all(
                re.fullmatch(c["value"], query.get(c["key"], [""])[0])
                for c in rule.get("has", [])
            ):
                self.send_response(307)
                self.send_header("Location", urlunsplit(("", "", rule["destination"], url.query, "")))
                self.end_headers()
                return None

        self.encoding = None
        self.directory = str(PUBLIC)
        for rule in CONFIG["rewrites"]:
            match = match_route(rule["source"], url.path)
            if not match:
                continue
            target = urlsplit(rule["destination"])
            self.path = re.sub(r":(\w+)", lambda m: match[m[1]], target.path)
            if target.netloc:
                self.directory = str(COMPANION)
                if self.path.startswith("/data/") and self.path.endswith(".json"):
                    self.path += ".br"
            if self.path.endswith(".json.gz"):
                self.encoding = "gzip"
            elif self.path.endswith(".json.br"):
                self.encoding = "br"
            if not Path(self.translate_path(self.path)).is_file():
                self.encoding = None
            break
        return super().send_head()

    def guess_type(self, path):
        return "application/json" if self.encoding else super().guess_type(path)

    def end_headers(self):
        if getattr(self, "encoding", None):
            self.send_header("Content-Encoding", self.encoding)
        super().end_headers()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8786)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), partial(MapHandler, directory=str(PUBLIC))) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
