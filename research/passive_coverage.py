"""Supplement the original rising-range screen with cross-minute drops."""

import csv, io, zipfile
from concurrent.futures import ThreadPoolExecutor
from research.passive_data import ROOT
from research.event_data import download


def downside(f):
    sym = f.name.split("-")[0]
    days = set()
    with zipfile.ZipFile(f) as z, z.open(z.namelist()[0]) as b:
        last = None
        for r in csv.reader(io.TextIOWrapper(b)):
            if r[0] == "open_time":
                continue
            ts = int(r[0])
            if ts >= 1797177600000:
                raise ValueError(f)
            hi, lo = float(r[2]), float(r[3])
            if last and ts % 86400000 and lo <= last * 0.96:
                from datetime import datetime, timezone

                date = (
                    datetime.fromtimestamp(ts / 1000, timezone.utc).date().isoformat()
                )
                days.add(ROOT / f"{sym}-aggTrades-{date}.zip")
            last = hi
    return days


if __name__ == "__main__":
    original = set((ROOT / "files.txt").read_text().splitlines())
    extra = sorted(
        f
        for f in set.union(*(downside(k) for k in ROOT.glob("*-1m-*.zip")))
        if str(f) not in original
    )
    print("extra", len(extra), flush=True)
    (ROOT / "extra.txt").write_text("".join(str(f) + "\n" for f in extra))
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(download, extra))
