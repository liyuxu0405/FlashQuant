"""Run the fixed strength rule directly on raw ZIPs, no imported trigger times."""

from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal as D
from pathlib import Path
import csv
import subprocess
import tempfile
import numpy as np
from engine import Trade, ladder
from research.replay import Replay
from research.confirm import execute

RAW = [("t", "=i8"), ("p", "=f8"), ("qty", "=f8"), ("ref", "=f8"), ("maker", "=i8")]


def signals(data, symbol):
    e = Replay(symbol, "P", lambda x: None)
    t, p = data["t"], data["p"]
    hits = np.flatnonzero(data["ref"])
    i = 0
    events = []
    while i < len(t) and not e.halt:
        if not e.active:
            i = max(i, t.searchsorted(e.cool.get(symbol, 0)))
            j = hits.searchsorted(i)
            if j == len(hits):
                break
            i = hits[j]
        x = Trade(
            int(t[i]),
            symbol,
            D(str(float(p[i]))),
            D(str(float(data["qty"][i]))),
            bool(data["maker"][i]),
            int(i),
        )
        if not e.active:
            ref = D(str(float(data["ref"][i])))
            if x.price >= ref * D("1.02"):
                e.begin(x, *ladder(e.m, e.r, e.lead.cash, -1, ref * D("1.04")))
        else:
            fresh = e.first is None
            e.advance(x, False)
            if fresh and e.first is not None:
                events.append(x.t)
        i += 1
    return events


def strength(data, events, symbol, date, delay, slip):
    t, p = data["t"], data["p"]
    m = Replay(symbol, "P", lambda x: None).m
    free = 0
    rows = []
    for start in events:
        if start < free or start % 86400000 >= 84300000:
            continue
        if (
            p[t.searchsorted(start + 180000, "right") - 1]
            <= p[t.searchsorted(start, "right") - 1]
        ):
            continue
        signal = start + 180001
        trade = execute(
            t,
            p,
            signal,
            1,
            float(m.step),
            float(m.minimum),
            delay,
            slip,
            hold=1800000,
            risk=0.052,
        )
        if trade:
            free = trade["end_ms"] + 60000
            rows.append(
                dict(
                    symbol=symbol,
                    date=date,
                    variant="strength",
                    start=start,
                    signal=signal,
                    **trade,
                )
            )
    return rows


def run(path):
    symbol, date = path.stem.split("-aggTrades-")
    if date >= "2026-12-14":
        raise ValueError(path)
    with tempfile.TemporaryDirectory(dir="runs") as td:
        raw = Path(td) / "raw"
        with raw.open("wb") as f, subprocess.Popen(
            ["unzip", "-p", path], stdout=subprocess.PIPE
        ) as proc:
            subprocess.run(["runs/scan"], stdin=proc.stdout, stdout=f, check=True)
            if proc.wait():
                raise ValueError(path)
        data = np.memmap(raw, dtype=RAW, mode="r")
        if data["t"][0] // 86400000 != data["t"][-1] // 86400000:
            raise ValueError(path)
        events = signals(data, symbol)
        print(path.name, len(events), flush=True)
        return (
            events,
            strength(data, events, symbol, date, 500, 0.001),
            strength(data, events, symbol, date, 1000, 0.002),
        )


if __name__ == "__main__":
    files = list(map(Path, Path("runs/extra/manifest.txt").read_text().splitlines()))
    if len(files) != 124 or not all(f.exists() for f in files):
        raise ValueError("incomplete November archives")
    with ProcessPoolExecutor(4) as pool:
        results = list(pool.map(run, files))
    for i, label in [(1, "extra_base"), (2, "extra_stress")]:
        rows = [r for result in results for r in result[i]]
        with open(f"runs/{label}.csv", "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
