"""Exploratory longer holding time. Do not use the final 35 min of a UTC day."""

import csv
from collections import Counter
import numpy as np
from research.confirm import ROOT, DT, decision, execute, stats

NAMES = {"dip": 1, "strength": 1, "weakness": -1}


def simulate(delay=500, slip=0.001):
    rows = []
    counts = Counter()
    for f in sorted(ROOT.glob("*.events")):
        symbol, date = f.stem.split("-aggTrades-")
        if date >= "2026-12-14":
            raise ValueError(date)
        step, minimum, *times = f.read_text().split()
        data = np.memmap(
            ROOT.parent / "extended" / f.with_suffix(".bin").name, dtype=DT, mode="r"
        )
        if np.any(np.diff(data["t"]) < 0) or data["t"].max() >= 1797177600000:
            raise ValueError(f)
        free = Counter()
        for start in map(int, times):
            if start % 86400000 >= 84300000:
                continue
            counts["events"] += 1
            lo, hi = data["t"].searchsorted([start, start + 2100001])
            t, p = data["t"][lo:hi], data["p"][lo:hi]
            ref = p[t.searchsorted(start, "right") - 1]
            after = p[t.searchsorted(start + 180000, "right") - 1]
            for name, side in NAMES.items():
                if start < free[name]:
                    continue
                if name == "dip":
                    when = decision("breakdown", t, p, start)
                    if when is None:
                        continue
                else:
                    if (after - ref) * side <= 0:
                        continue
                    when = start + 180001
                trade = execute(
                    t,
                    p,
                    when,
                    side,
                    float(step),
                    float(minimum),
                    delay,
                    slip,
                    hold=1800000,
                    risk=0.052,
                )
                if trade:
                    free[name] = trade["end_ms"] + 60000
                    rows.append(
                        dict(
                            symbol=symbol,
                            date=date,
                            variant=name,
                            start=start,
                            signal=when,
                            **trade,
                        )
                    )
    if counts["events"] != 748:
        raise ValueError(counts)
    return rows


if __name__ == "__main__":
    for label, delay, slip in [("long_base", 500, 0.001), ("long_stress", 1000, 0.002)]:
        rows = simulate(delay, slip)
        with open(ROOT.parent / f"{label}.csv", "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(label)
        stats(rows, NAMES)
