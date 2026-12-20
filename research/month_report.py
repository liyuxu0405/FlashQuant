"""Select one global position at a time in signal order. Include no-trade days."""

import csv
import json
from pathlib import Path
from collections import Counter
import numpy as np
from research.score import one_slot, score


def summary(rows, days):
    a = list(one_slot(rows))
    result = score(a)
    for key in ("lead", "copy"):
        daily = Counter()
        for r in a:
            daily[r["date"]] += float(r[key])
        v = np.array([daily[d] for d in days])
        sums = np.random.default_rng(1203).choice(v, size=(10000, len(v))).sum(axis=1)
        result[key]["daily_ci"] = np.round(
            np.quantile(sums, [0.025, 0.975]), 3
        ).tolist()
    return result


def periods(rows):
    calendar = [
        str(d) for d in np.arange("2026-10-01", "2026-12-01", dtype="datetime64[D]")
    ]
    for mode in ("base", "stress"):
        for name in ("strength", "aligned"):
            for month in ("11", "10", "both"):
                days = [d for d in calendar if month == "both" or d[5:7] == month]
                sub = [
                    r
                    for r in rows
                    if r["date"] in days and r["mode"] == mode and r["variant"] == name
                ]
                if sub:
                    yield mode, name, month, summary(sub, days)


if __name__ == "__main__":
    with open("runs/directions.csv") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for mode, name, month, result in periods(rows):
        out["_".join([mode, name, month])] = result
        print(
            mode,
            name,
            month,
            result["trades"],
            result["lead"]["net"],
            result["filled"],
            result["copy"]["net"],
            result["copy"]["daily_ci"],
        )
    Path("runs/month_score.json").write_text(json.dumps(out, indent=2) + "\n")
