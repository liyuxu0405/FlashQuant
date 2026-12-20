"""Locked July 2026 check, same symbols, two fixed directions. No P archive input."""

import csv
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
import json
import numpy as np
from research import extra_data as source
from research.regime import process, OUT
from research.month_report import summary


def main():
    source.MONTH = "2026-07"
    source.START = 1782864000000
    source.END = 1785542400000
    source.DIR = Path("runs/july")
    source.DIR.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    symbols = sorted({f.name.split("-")[0] for f in Path("runs/opt").glob("*.events")})
    if len(symbols) != 14:
        raise ValueError("expected study universe")
    paths = []
    with ThreadPoolExecutor(8) as pool:
        for symbol, days in pool.map(source.candidates, symbols):
            paths.extend(
                source.DIR / f"{symbol}-aggTrades-{d}.zip" for d in sorted(days)
            )
        print("July files", len(paths), flush=True)
        (source.DIR / "manifest.txt").write_text("".join(str(f) + "\n" for f in paths))
        with ProcessPoolExecutor(4) as workers:
            for job in [pool.submit(source.download, path) for path in paths]:
                job.result()
            if not all(path.exists() for path in paths):
                raise ValueError("incomplete archives")
            list(workers.map(process, sorted(paths, key=lambda f: -f.stat().st_size)))
    rows = [
        r
        for f in paths
        for r in json.loads((OUT / (f.stem + ".json")).read_text())["rows"]
    ]
    with open("runs/july.csv", "w", newline="") as out:
        w = csv.DictWriter(out, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["signal"], r["symbol"])))
    days = [
        str(d) for d in np.arange("2026-07-01", "2026-08-01", dtype="datetime64[D]")
    ]
    result = {}
    for mode in ("base", "stress"):
        for name in ("strength", "aligned"):
            result[mode + "_" + name] = summary(
                [r for r in rows if r["mode"] == mode and r["variant"] == name], days
            )
    Path("runs/july_score.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
