"""Fixed size diagnostics for the strength candidate. Closed-trade DD only."""

from collections import defaultdict
import csv
from pathlib import Path
import numpy as np


def one_slot(rows):
    free = 0
    for r in sorted(rows, key=lambda r: (int(r["signal"]), r["symbol"])):
        if int(r["signal"]) >= free:
            yield r
            free = int(r["end_ms"]) + 60000


def score(rows):
    result = dict(
        trades=len(rows),
        filled=sum(r["status"] == "filled" for r in rows),
        dates=len({r["date"] for r in rows}),
    )
    for account, capital in [("lead", 1000), ("copy", 200)]:
        daily = defaultdict(float)
        by_coin = defaultdict(float)
        values = []
        for r in sorted(rows, key=lambda r: int(r["end_ms"])):
            v = float(r[account])
            daily[r["date"]] += v
            by_coin[r["symbol"]] += v
            values.append(v)
        v = np.array(list(daily.values()))
        boot = np.random.default_rng(1203).choice(v, size=(10000, len(v))).sum(axis=1)
        equity = capital + np.cumsum([0.0] + values)
        net = sum(values)
        result[account] = dict(
            net=round(net, 3),
            wins=sum(x > 0 for x in values),
            without_top_day=round(net - max(daily.values(), default=0), 3),
            without_top_coin=round(net - max(by_coin.values(), default=0), 3),
            without_top2_coins=round(
                net - sum(sorted(by_coin.values(), reverse=True)[:2]), 3
            ),
            closed_dd_pct=round(
                float(100 * (1 - equity / np.maximum.accumulate(equity)).max()), 3
            ),
            daily_ci=np.round(np.quantile(boot, [0.025, 0.975]), 3).tolist(),
        )
    return result


if __name__ == "__main__":
    for name in ["long_base", "long_stress", "extra_base", "extra_stress"]:
        f = Path("runs") / (name + ".csv")
        if f.exists():
            with f.open() as stream:
                rows = [r for r in csv.DictReader(stream) if r["variant"] == "strength"]
            print(name, score(rows))
            print(name, "one_slot", score(list(one_slot(rows))))
