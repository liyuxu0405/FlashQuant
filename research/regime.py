"""Exploratory follow-up: a positive three-minute impulse above/below UTC open.
Test both the unfiltered long and the same signal with direction aligned to UTC open.
"""

from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
import csv
import json
import sys
import tempfile
import subprocess
import numpy as np
from research.independent import RAW, signals
from research.replay import market
from research.confirm import execute

OUT = Path("runs/monthly")


def process(f, output=None, raw_only=False):
    symbol, date = f.stem.split("-aggTrades-")
    if str(np.datetime64(date, "D")) != date or date >= "2026-12-14":
        raise ValueError(f)
    result = output or OUT / (f.stem + ".json")
    if result.exists():
        return
    with tempfile.TemporaryDirectory(dir="runs") as tmp:
        raw = Path(tmp) / "raw"
        with raw.open("wb") as out, subprocess.Popen(
            ["unzip", "-p", f], stdout=subprocess.PIPE
        ) as unzip:
            subprocess.run(["runs/scan"], stdin=unzip.stdout, stdout=out, check=True)
            if unzip.wait():
                raise ValueError(f)
        data = np.memmap(raw, dtype=RAW, mode="r")
        t, p = data["t"], data["p"]
        day = int(np.datetime64(date, "D").astype(int)) * 86400000
        if t[0] < day or t[-1] >= day + 86400000:
            raise ValueError(f)
        m = market(symbol)
        if not raw_only and f.parent.name == "opt":
            # Archived event list cross-checked independently by audit_raw.py.
            events = list(map(int, f.with_suffix(".events").read_text().split()[2:]))
        else:
            events = signals(data, symbol)
        rows = []
        for start in events:
            if start % 86400000 >= 84300000:
                continue
            ref = p[t.searchsorted(start, "right") - 1]
            at = p[t.searchsorted(start + 180000, "right") - 1]
            if at <= ref:
                continue
            for name, side in [("strength", 1), ("aligned", 1 if at > p[0] else -1)]:
                for mode, delay, slip in [
                    ("base", 500, 0.001),
                    ("stress", 1000, 0.002),
                ]:
                    when = start + 180001
                    trade = execute(
                        t,
                        p,
                        when,
                        side,
                        float(m.step),
                        float(m.minimum),
                        delay,
                        slip,
                        hold=1800000,
                        risk=0.052,
                        known_price=at,
                    )
                    if trade:
                        rows.append(
                            dict(
                                symbol=symbol,
                                date=date,
                                variant=name,
                                mode=mode,
                                side=side,
                                start=start,
                                signal=when,
                                **trade,
                            )
                        )
        result.with_suffix(".tmp").write_text(
            json.dumps(dict(events=events, rows=rows))
        )
        result.with_suffix(".tmp").rename(result)
        print(f.name, len(events), len(rows), flush=True)


def files(month):
    folder = Path("runs/extra" if month == "11" else "runs/october")
    extra = list(map(Path, (folder / "manifest.txt").read_text().splitlines()))
    archive = list(Path("runs/opt").glob(f"*-aggTrades-2026-{month}-*.zip"))
    return extra + archive


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    months = sys.argv[1:] or ["11", "10"]
    selected = [f for mo in months for f in files(mo)]
    if not all(f.exists() for f in selected):
        raise ValueError("missing files")
    with ProcessPoolExecutor(4) as pool:
        jobs = [
            pool.submit(process, f)
            for f in sorted(selected, key=lambda f: -f.stat().st_size)
        ]
        for job in as_completed(jobs):
            job.result()
    rows = []
    for f in selected:
        rows.extend(json.loads((OUT / (f.stem + ".json")).read_text())["rows"])
    with open("runs/directions.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["signal"], r["symbol"])))
