"""Run the boarding/alighting R and attach the campus-wide section load companion."""
import argparse
import subprocess
import sys
from datetime import date
from pathlib import Path

from model import ROOT, predict, with_replay, write_table


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("point","forecast","replay"))
    parser.add_argument("day")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--service", choices=("regular","peak"), default="peak")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--donor")
    parser.add_argument("--queue-output", type=Path)
    args = parser.parse_args()
    day = date.fromisoformat(args.day).strftime("%Y%m%d")
    path = args.output.with_name(args.output.name + ".city-loads.csv")
    if args.queue_output and args.queue_output.resolve() == path.resolve():
        parser.error("Queue and city-load outputs require separate paths")
    rows = predict(day, args.service)
    cmd = [sys.executable, str(ROOT / "261208161501/forecast.py"), *sys.argv[1:]]
    subprocess.run(cmd, check=True)
    write_table(path, with_replay(rows, day) if args.mode == "replay" else rows.values())


if __name__ == "__main__":
    main()
