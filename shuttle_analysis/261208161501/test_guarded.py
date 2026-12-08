import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from forecast import scenario
from guarded import HERE, TRAIN, cells, data, previous, protected_forecast
from reconcile import extract_margins, reconcile


class Guards(unittest.TestCase):
    def test_source_cutoff(self):
        import guarded

        seen = []

        def track(day):
            seen.append(day)
            return data(day)

        guarded.fit.cache_clear()
        with patch.object(guarded, "data", track):
            protected_forecast("20261126")
        self.assertTrue(seen)
        self.assertTrue(all(d < "20261126" for d in seen))

    def test_replay_and_other_weekday(self):
        for day, mode in [("20261203", "replay"), ("20261208", "forecast")]:
            a, src = previous.run(day, mode)
            b, _, _, source, other = scenario(day, mode, "peak", None, 0)
            self.assertEqual((a, src), (b, source))
            self.assertFalse(other)

    def test_sparse_and_missing_alightings(self):
        factors, _, _ = protected_forecast("20261210")
        self.assertTrue(factors)
        for (_, (_, _, dest, h)), factor in factors.items():
            self.assertNotEqual(dest, "unknown")
            self.assertGreaterEqual(h, 0)
            self.assertTrue(0.75 <= factor <= 1)
            for d in TRAIN:
                self.assertTrue(any(cell[2:] == (dest, h) for cell in cells(d)))

    def test_bad_margins(self):
        profile = extract_margins("20261126")
        profile["boards"][0][-1] += 1
        with self.assertRaises(ValueError):
            reconcile(cells(TRAIN[0]), profile)

    def test_command_outputs(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "point.csv"
            run = subprocess.run(
                [
                    sys.executable,
                    str(HERE / "forecast.py"),
                    "point",
                    "20261210",
                    "--output",
                    str(dest),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            info = json.loads(run.stdout)
            self.assertLess(info["estimate"], info["previous"])
            with dest.open(encoding="utf-8-sig") as f:
                row = next(r for r in csv.DictReader(f) if r["metric"] == "total")
            self.assertAlmostEqual(float(row["estimate"]), info["estimate"])
            profile = Path(folder) / "margins.json"
            profile.write_text(json.dumps(extract_margins("20261126")), encoding="utf8")
            estimate = Path(folder) / "od.csv"
            subprocess.run(
                [
                    sys.executable,
                    str(HERE / "reconcile.py"),
                    str(profile),
                    "--output",
                    str(estimate),
                ],
                check=True,
            )
            with (Path(folder) / "od.csv.margins.csv").open(encoding="utf-8-sig") as f:
                total = sum(
                    int(row["card_count"])
                    for row in csv.DictReader(f)
                    if row["measure"] == "boarding"
                )
            self.assertEqual(total, 105)


if __name__ == "__main__":
    unittest.main()
