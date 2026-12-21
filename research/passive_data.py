"""Public USD-M history for a fixed calendar sample; no live endpoints."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from research import extra_data as source

ROOT = Path("runs/passive")
MONTHS = ["2026-06", "2026-07", "2026-10", "2026-11"]


def main():
    ROOT.mkdir(exist_ok=True)
    symbols = sorted({f.name.split("-")[0] for f in Path("runs/opt").glob("*.events")})
    if len(symbols) != 14:
        raise ValueError(symbols)
    files = []
    with ThreadPoolExecutor(12) as pool:
        for month in MONTHS:
            source.DIR = ROOT
            source.MONTH = month
            source.START = int(np.datetime64(month, "ms").astype(int))
            source.END = int(
                (np.datetime64(month, "M") + 1).astype("datetime64[ms]").astype(int)
            )
            jobs = [
                pool.submit(
                    source.candidates,
                    s,
                    1780582500000 if s == "BTWUSDT" and month == "2026-06" else None,
                )
                for s in symbols
            ]
            for job in jobs:
                symbol, days = job.result()
                files.extend(ROOT / f"{symbol}-aggTrades-{date}.zip" for date in days)
        files.sort(key=lambda p: (p.stem[-10:], p.name))
        (ROOT / "files.txt").write_text("".join(str(f) + "\n" for f in files))
        print(len(files), flush=True)
        list(pool.map(source.download, files))
    if not all(f.exists() for f in files):
        raise ValueError("incomplete")


if __name__ == "__main__":
    main()
