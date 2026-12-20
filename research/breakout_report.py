"""Compare single-slot paths, including foregone trades and incremental entries."""

from collections import Counter
from pathlib import Path
import csv
import json
import sys
import numpy as np
from research.breakout import RULES, CACHE, paths
from research.score import one_slot
from research.exit_check import OUT, POLICIES


def eligible(row, rule):
    if "policy" in row or rule in POLICIES:
        return row.get("policy") == rule
    if rule == "exit3":
        return row["early"]
    return not row["early"] and (rule == "strength" or row[rule])


def identity(r):
    return (r["symbol"], r["start"])


def measures(rows, reference, account, days):
    capital = 1000 if account == "lead" else 200
    cash = peak = capital
    dd = fees = 0.0
    daily = Counter()
    symbols = Counter()
    old = {identity(r): r[account + "_mtm"]["net"] for r in reference}
    new = {identity(r): r[account + "_mtm"]["net"] for r in rows}
    for r in rows:
        m = r[account + "_mtm"]
        for high, low in m["lows"]:
            dd = max(dd, 1 - (cash + low) / max(peak, cash + high))
        peak = max(peak, cash + m["high"])
        cash += m["net"]
        fees += m["charge"]
        daily[r["date"]] += m["net"]
        symbols[r["symbol"]] += m["net"]
    delta = daily.copy()
    for r in reference:
        delta[r["date"]] -= r[account + "_mtm"]["net"]
    arr = np.array([delta[d] for d in days])
    sims = np.random.default_rng(1203).choice(arr, size=(10000, len(days))).sum(axis=1)
    net_arr = np.array([daily[d] for d in days])
    net_sims = (
        np.random.default_rng(1203).choice(net_arr, size=(10000, len(days))).sum(axis=1)
    )
    common = old.keys() & new.keys()
    return dict(
        net=cash - capital,
        wins=sum(v > 0 for v in new.values()),
        funding_cost=fees,
        dd_pct=dd * 100,
        net_ci=np.quantile(net_sims, [0.025, 0.975]).tolist(),
        without_best_day=cash - capital - max(daily.values(), default=0),
        without_top2=cash - capital - sum(sorted(symbols.values(), reverse=True)[:2]),
        delta=sum(arr),
        delta_ci=np.quantile(sims, [0.025, 0.975]).tolist(),
        avoided=-sum(old[k] for k in sorted(old.keys() - new.keys()) if old[k] < 0),
        forgone=sum(old[k] for k in sorted(old.keys() - new.keys()) if old[k] > 0),
        new=sum(new[k] for k in sorted(new.keys() - old.keys())),
        common_delta=sum(new[k] - old[k] for k in sorted(common)),
        keep_top10=sum(k in new for k in sorted(old, key=old.get, reverse=True)[:10]),
    )


def report(months):
    folder = Path("runs/comparison")
    folder.mkdir(exist_ok=True)
    source = []
    for month in months:
        for f in paths(month):
            source.extend(json.loads((CACHE / (f.stem + ".json")).read_text()))
            source.extend(json.loads((OUT / (f.stem + ".json")).read_text()))
    scores = {}
    ledger = []
    for mode in ["base", "stress"]:
        for label, period in [(m, [m]) for m in months] + [("all", months)]:
            days = [
                str(d)
                for d in np.arange("2026-06-01", "2026-12-01", dtype="datetime64[D]")
                if str(d)[5:7] in period
            ]
            pool = [r for r in source if r["mode"] == mode and r["date"][5:7] in period]
            for rule in RULES + POLICIES:
                rows = list(one_slot(r for r in pool if eligible(r, rule)))
                if rule == "strength":
                    reference = rows
                if label == "all":
                    for r in rows:
                        ledger.append(
                            dict(
                                rule=rule,
                                **{
                                    k: v
                                    for k, v in r.items()
                                    if not k.endswith("_mtm") and k != "policy"
                                },
                                lead_net=r["lead_mtm"]["net"],
                                copy_net=r["copy_mtm"]["net"]
                            )
                        )
                summary = dict(
                    count=len(rows),
                    filled=sum(r["status"] == "filled" for r in rows),
                    early_exits=sum(
                        r["reason"] in ("exit3", "lock", "extend") for r in rows
                    ),
                )
                for account in ["lead", "copy"]:
                    summary[account] = measures(rows, reference, account, days)
                scores["_".join([mode, label, rule])] = summary
                print(
                    mode,
                    label,
                    rule,
                    len(rows),
                    summary["lead"]["wins"],
                    summary["filled"],
                    summary["copy"]["wins"],
                    *[
                        round(summary[a][k], 2)
                        for a in ["lead", "copy"]
                        for k in ["net", "dd_pct"]
                    ]
                )
    (folder / "summary.json").write_text(json.dumps(scores, indent=2) + "\n")
    with (folder / "selected.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(ledger[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(ledger)


if __name__ == "__main__":
    report(sys.argv[1:] or ["06", "07", "10", "11"])
