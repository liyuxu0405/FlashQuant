"""One completed position is one observation. Missed copies do not enter win rate."""

import csv
import json
from collections import Counter
from pathlib import Path
from statistics import mean
import numpy as np
from research.breakout import CACHE
from research.breakout_report import measures
from research.winrate import OUT, MONTHS, paths
from research.score import one_slot


def stats(rows, reference, key, days):
    m = measures(rows, reference, key, days)
    filled = [r for r in rows if key == "lead" or r["status"] == "filled"]
    pnl = [r[key + "_mtm"]["net"] for r in filled]
    wins = [v for v in pnl if v > 0]
    losses = [-v for v in pnl if v < 0]
    m.update(
        n=len(pnl),
        rate=100 * len(wins) / len(pnl),
        avg_win=mean(wins),
        avg_loss=mean(losses),
        loss_multiple=mean(losses) / mean(wins),
        profit_factor=sum(wins) / sum(losses),
        worst=min(pnl),
        reasons=dict(Counter(r["reason"] for r in filled)),
    )
    return m


def report():
    cases = {"strength": [], "small": []}
    for month in MONTHS:
        for f in paths(month):
            name = f.stem + ".json"
            base = [r for r in json.loads((CACHE / name).read_text()) if not r["early"]]
            small = json.loads((OUT / name).read_text())
            for key in ("signal", "mode", "status", "entry_ms"):
                if [r[key] for r in base] != [r[key] for r in small]:
                    raise ValueError((f, key))
            cases["strength"].extend(base)
            cases["small"].extend(small)
    calendar = [
        str(d)
        for d in np.arange("2026-06-01", "2026-12-01", dtype="datetime64[D]")
        if str(d)[5:7] in MONTHS
    ]
    scores = {}
    records = []
    for mode in ("base", "stress"):
        for month in (*MONTHS, "all"):
            days = [d for d in calendar if month == "all" or d[5:7] == month]
            for rule, candidates in cases.items():
                rows = list(
                    one_slot(
                        r for r in candidates if r["mode"] == mode and r["date"] in days
                    )
                )
                if rule == "strength":
                    reference = rows
                summary = {k: stats(rows, reference, k, days) for k in ("lead", "copy")}
                scores["_".join((mode, month, rule))] = summary
                print(
                    mode,
                    month,
                    rule,
                    *[
                        round(summary[k][field], 3)
                        for k in ("lead", "copy")
                        for field in ("n", "wins", "rate", "net", "dd_pct")
                    ]
                )
                if month == "all":
                    for r in rows:
                        records.append(
                            dict(
                                rule=rule,
                                **{
                                    k: r[k]
                                    for k in (
                                        "mode",
                                        "symbol",
                                        "date",
                                        "signal",
                                        "entry_ms",
                                        "end_ms",
                                        "reason",
                                        "status",
                                    )
                                },
                                lead=r["lead_mtm"]["net"],
                                copy=r["copy_mtm"]["net"]
                            )
                        )
    folder = Path("runs/winrate")
    folder.mkdir(exist_ok=True)
    (folder / "stats.json").write_text(json.dumps(scores, indent=2) + "\n")
    with (folder / "ledger.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(records[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(records)


if __name__ == "__main__":
    report()
