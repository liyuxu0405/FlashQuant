"""Evaluate fixed reversal accounts independently. No mixing of winning months."""

import csv
import json
from pathlib import Path
from datetime import date, timedelta
from collections import Counter
from research.reversal import MONTHS, OUT, paths
from research.score import one_slot
from research.winrate_report import stats


def rolling(rows, key):
    windows = []
    for month in (6, 10):
        for offset in range(32):
            start = date(2026, month, 1) + timedelta(days=offset)
            lo, hi = start.isoformat(), (start + timedelta(days=30)).isoformat()
            pnl = [
                r[key + "_mtm"]["net"]
                for r in rows
                if lo <= r["date"] < hi and (key == "lead" or r["copies"])
            ]
            if pnl:
                windows.append(
                    (sum(v > 0 for v in pnl) / len(pnl), lo, len(pnl), sum(pnl))
                )
    return dict(
        best=max(windows),
        total=len(windows),
        ninety=sum(w[0] >= 0.9 for w in windows),
        pass_both=sum(w[0] >= 0.9 and w[3] > 0 for w in windows),
    )


def report():
    data = []
    for m in MONTHS:
        for f in paths(m):
            data.extend(json.loads((OUT / (f.stem + ".json")).read_text()))
            data.extend(
                json.loads((Path("runs/two_level") / (f.stem + ".json")).read_text())
            )
    calendar = [
        (date(2026, m, 1) + timedelta(days=i)).isoformat()
        for m in [6, 10]
        for i in range(61)
    ]
    scores = {}
    ledger = []
    for mode in ("base", "stress"):
        for direction, side in [("both", 0), ("dip", 1), ("spike", -1)]:
            for rule in ["direct", "confirm", "ladder"] + (
                ["two"] if direction == "dip" else []
            ):
                rows = list(
                    one_slot(
                        r
                        for r in data
                        if r["mode"] == mode
                        and r["rule"] == rule
                        and (not side or side == r["side"])
                    )
                )
                if rule == "direct":
                    reference = rows
                name = "_".join([mode, direction, rule])
                result = dict(levels=dict(Counter(r["levels"] for r in rows)))
                for key in ("lead", "copy"):
                    x = stats(rows, reference, key, calendar)
                    x["rolling"] = rolling(rows, key)
                    x["exhausted"] = bool(x["dd_pct"] >= 100)
                    if x["exhausted"]:
                        x["dd_pct"] = None
                    x["months"] = {}
                    for m in MONTHS:
                        pnls = [
                            r[key + "_mtm"]["net"]
                            for r in rows
                            if r["date"][5:7] == m and (key == "lead" or r["copies"])
                        ]
                        x["months"][m] = dict(
                            n=len(pnls), wins=sum(y > 0 for y in pnls), net=sum(pnls)
                        )
                    result[key] = x
                scores[name] = result
                print(
                    name,
                    *[
                        round(result[k][v], 3) if result[k][v] is not None else None
                        for k in ("lead", "copy")
                        for v in ("n", "wins", "rate", "net", "dd_pct", "worst")
                    ]
                )
                for r in rows:
                    ledger.append(
                        dict(
                            portfolio=name,
                            **{k: v for k, v in r.items() if not k.endswith("_mtm")},
                            lead_net=r["lead_mtm"]["net"],
                            copy_net=r["copy_mtm"]["net"]
                        )
                    )
    target = Path("runs/reversal_stats")
    target.mkdir(exist_ok=True)
    (target / "stats.json").write_text(json.dumps(scores, indent=2) + "\n")
    with (target / "ledger.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(ledger[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(ledger)


if __name__ == "__main__":
    report()
