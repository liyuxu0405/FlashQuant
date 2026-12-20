"""Frozen dip entry comparisons. No trade outcome fields in the gate function."""

import csv, io, json, zipfile
from collections import Counter
from datetime import datetime, timezone, date, timedelta
from pathlib import Path
from research.dip_data import ROOT, cohort
from research.dip_tape import OUT
from research.reversal import MONTHS
from research.reversal_report import rolling
from research.score import one_slot
from research.winrate_report import stats

GATES = {
    "original": "original",
    "btc": "original",
    "oi": "original",
    "liquidity": "original",
    "wait": "original",
    "seller": "wait",
    "price": "wait",
    "joint": "wait",
}


def read_csv(f):
    with zipfile.ZipFile(f) as z, z.open(z.namelist()[0]) as stream:
        yield from csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig"))


def read_oi(f, symbol):
    values = {}
    for row in read_csv(f):
        t = (
            int(
                datetime.strptime(row["create_time"], "%Y-%m-%d %H:%M:%S")
                .replace(tzinfo=timezone.utc)
                .timestamp()
            )
            * 1000
        )
        if t >= 1797177600000 or row["symbol"] != symbol or t in values:
            raise ValueError((symbol, t))
        if row["sum_open_interest"]:
            oi = float(row["sum_open_interest"])
            if 0 < oi < float("inf"):
                values[t] = oi
    return values


def context(ts, btc, oi):
    # Only bars fully closed by ts minus one second. Lag OI by a full 5-minute interval.
    minute = ((ts - 1000) // 60000 - 1) * 60000
    stamp = (ts // 300000 - 1) * 300000
    change = (
        oi[stamp] / oi[stamp - 300000] - 1
        if stamp in oi and stamp - 300000 in oi
        else None
    )
    return btc.get(minute), change


def gates(x, market, change):
    good = x is not None and x["valid"]
    seller = good and x["after"] < x["before"] and x["buy"] > x["after"]
    price = good and x["held"]
    return dict(
        original=True,
        btc=market is not None and market >= 0,
        oi=change is not None and change < 0,
        liquidity=x is not None and x["near"] >= 1000,
        wait=True,
        seller=seller,
        price=price,
        joint=seller and price,
    )


def evaluate():
    btc = {}
    for m in MONTHS:
        for r in read_csv(ROOT / f"BTCUSDT-1m-2026-{m}.zip"):
            stamp = int(r["open_time"])
            if stamp >= 1797177600000 or stamp in btc:
                raise ValueError(stamp)
            btc[stamp] = float(r["close"]) / float(r["open"]) - 1
    if len(btc) != 122 * 1440:
        raise ValueError(len(btc))
    entries = {k: [] for k in GATES}
    counts = Counter()
    for f, old in cohort():
        oi = read_oi(
            ROOT / f.name.replace("aggTrades", "metrics"), f.name.split("-")[0]
        )
        data = json.loads((OUT / (f.stem + ".json")).read_text())
        if len(data) != len(old):
            raise ValueError(f)
        for row, new in zip(old, data):
            ts = row["start"]
            if (
                ts != new["start"]
                or row["mode"] != new["mode"]
                or new["wait"]["signal"] != ts + 5001
            ):
                raise ValueError(f)
            market, change = context(ts, btc, oi)
            x = new["features"]
            if not x or x["observed_ms"] > ts + 5000:
                raise ValueError(f)
            flags = gates(x, market, change)
            for trade, audit in (
                (row, new["original_cost"]),
                (new["wait"], new["wait_cost"]),
            ):
                trade["costs"] = audit
                for a in ("lead", "copy"):
                    cost = audit[a]
                    marks = trade[a + "_mtm"]
                    value = (
                        cost["gross"] - cost["fee"] - cost["slippage"] - marks["charge"]
                    )
                    if abs(value - marks["net"]) > 1e-8:
                        raise ValueError(("cost mismatch", f, ts, a))
            if row["mode"] == "base":
                counts.update(
                    {
                        "candidates": 1,
                        "btc_known": int(market is not None),
                        "oi_known": int(change is not None),
                        "tape_valid": int(bool(x and x["valid"])),
                    }
                )
            for k, allow in flags.items():
                if allow:
                    entries[k].append(
                        new["wait"] if k == "wait" or GATES[k] == "wait" else row
                    )
    return entries, counts


def report():
    data, counts = evaluate()
    print(counts)
    days = [
        str(date(2026, m, 1) + timedelta(days=i)) for m in [6, 10] for i in range(61)
    ]
    results = {}
    ledger = []
    for mode in ["base", "stress"]:
        paths = {
            k: list(one_slot(r for r in rows if r["mode"] == mode))
            for k, rows in data.items()
        }
        for k, rows in paths.items():
            name = mode + "_" + k
            base = paths[GATES[k]]
            result = dict(
                reference=GATES[k],
                candidates=len(data[k]) // 2,
                levels=dict(Counter(r["levels"] for r in rows)),
            )
            for account in ["lead", "copy"]:
                x = stats(rows, base, account, days)
                x["costs"] = {
                    c: sum(r["costs"][account][c] for r in rows)
                    for c in ("gross", "fee", "slippage")
                }
                x["rolling"] = rolling(rows, account)
                x["months"] = {}
                for m in MONTHS:
                    values = [
                        r[account + "_mtm"]["net"]
                        for r in rows
                        if r["date"][5:7] == m and (account == "lead" or r["copies"])
                    ]
                    x["months"][m] = dict(
                        n=len(values), wins=sum(v > 0 for v in values), net=sum(values)
                    )
                result[account] = x
            for r in rows:
                ledger.append(
                    dict(
                        portfolio=name,
                        **{
                            a: r[a]
                            for a in [
                                "symbol",
                                "date",
                                "start",
                                "signal",
                                "entry_ms",
                                "end_ms",
                                "levels",
                                "copies",
                                "reason",
                            ]
                        },
                        **{
                            a + "_" + c: r["costs"][a][c]
                            for a in ("lead", "copy")
                            for c in ("gross", "fee", "slippage")
                        },
                        lead_funding=r["lead_mtm"]["charge"],
                        copy_funding=r["copy_mtm"]["charge"],
                        lead=r["lead_mtm"]["net"],
                        copy=r["copy_mtm"]["net"],
                    )
                )
            results[name] = result
            print(
                name,
                *[
                    round(result[a][field], 3)
                    for a in ["lead", "copy"]
                    for field in ["n", "wins", "rate", "net", "dd_pct"]
                ],
            )
    dest = Path("runs/dip_results")
    dest.mkdir(exist_ok=True)
    (dest / "stats.json").write_text(
        json.dumps(dict(coverage=counts, results=results), indent=2) + "\n"
    )
    with (dest / "ledger.csv").open("w", newline="") as s:
        w = csv.DictWriter(s, fieldnames=ledger[0].keys(), lineterminator="\n")
        w.writeheader()
        w.writerows(ledger)


if __name__ == "__main__":
    report()
