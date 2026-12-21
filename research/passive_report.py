"""Simulate account-level reservation before order acceptance, including misses."""

from collections import Counter
from datetime import date, timedelta
import csv, io, json, zipfile
from pathlib import Path
from research.passive import OUT, files, ROOT
from research.winrate_report import stats

PLANS = {
    "trend": ("trend",),
    "pullback": ("pullback",),
    "dip": ("dip",),
    "dual": ("dual",),
    "trend_dip": ("trend", "dip"),
    "trend_dual": ("trend", "dual"),
}
DAYS = [str(date(2026, m, 1) + timedelta(days=i)) for m in [6, 10] for i in range(61)]


def schedule(source, kinds):
    free = 0
    rows = []
    empty = 0
    ordered = sorted(
        (r for r in source if r["kind"] in kinds),
        key=lambda r: (r["signal"], kinds.index(r["kind"]), r["symbol"]),
    )
    for r in ordered:
        if r["signal"] < free:
            continue
        free = r["end_ms"]
        if r["reason"] == "unfilled":
            empty += 1
        else:
            free += 60000
            rows.append(r)
    return rows, empty


def reconcile(rows, mode):
    with zipfile.ZipFile("research/results/breakout.zip") as z:
        ref = [
            r
            for r in csv.DictReader(io.StringIO(z.read("selected.csv").decode()))
            if r["rule"] == "strength" and r["mode"] == mode
        ]
    fields = ("signal", "entry_ms", "end_ms")
    if len(rows) != len(ref):
        raise ValueError((mode, len(rows), len(ref)))
    for r, b in zip(rows, ref):
        if (
            r["symbol"] != b["symbol"]
            or any(r[k] != int(b[k]) for k in fields)
            or any(
                abs(r[a + "_mtm"]["net"] - float(b[a + "_net"])) > 1e-8
                for a in ("lead", "copy")
            )
        ):
            raise ValueError((r["symbol"], r["signal"], b["symbol"], b["signal"]))
    return len(rows)


def trade_id(r):
    return (r["symbol"], r["signal"], r["kind"])


def windows(rows, a):
    trades = [r for r in rows if a == "lead" or r["status"] == "filled"]
    results = []
    for start in DAYS:
        end = str(date.fromisoformat(start) + timedelta(days=29))
        if end not in DAYS:
            continue
        vals = [r[a + "_mtm"]["net"] for r in trades if start <= r["date"] <= end]
        results.append(
            dict(start=start, n=len(vals), wins=sum(x > 0 for x in vals), net=sum(vals))
        )
    return results


def indexed(rows):
    return [
        dict(r, start=(r["signal"], "P" if r["kind"] in ("trend", "pullback") else "Q"))
        for r in rows
    ]


def copy_bridge(rows):
    """Compare to one fifth of lead PnL; separate skipped orders and fill quality."""
    missed = [r for r in rows if r["status"] != "filled"]
    filled = [r for r in rows if r["status"] == "filled"]
    target = sum(r["lead_mtm"]["net"] for r in rows) / 5
    skip = -sum(r["lead_mtm"]["net"] for r in missed) / 5
    execution = sum(r["copy_mtm"]["net"] - r["lead_mtm"]["net"] / 5 for r in filled)
    net = sum(r["copy_mtm"]["net"] for r in filled)
    if abs(target + skip + execution - net) > 1e-7:
        raise ValueError("copy attribution")
    return dict(
        ideal=target,
        miss_delta=skip,
        filled_delta=execution,
        actual=net,
        missed_by_reason=dict(Counter(r["status"] for r in missed)),
        missed_wins=sum(r["lead_mtm"]["net"] > 0 for r in missed),
        flipped_losses=sum(
            r["lead_mtm"]["net"] > 0 and r["copy_mtm"]["net"] <= 0 for r in filled
        ),
        flipped_wins=sum(
            r["lead_mtm"]["net"] <= 0 and r["copy_mtm"]["net"] > 0 for r in filled
        ),
    )


def evaluate(rows, ref):
    summary = {
        "reasons": dict(Counter(r["reason"] for r in rows)),
        "kinds": dict(Counter(r["kind"] for r in rows)),
    }
    summary["copy_bridge"] = copy_bridge(rows)
    reference = {trade_id(r) for r in ref}
    retained = {trade_id(r) for r in rows}
    summary["lost_trend"] = len(reference - retained)
    summary["added"] = len(retained - reference)
    for a in ("lead", "copy"):
        m = stats(indexed(rows), indexed(ref), a, DAYS)
        m["breakeven_pct"] = 100 * m["avg_loss"] / (m["avg_win"] + m["avg_loss"])
        m["rolling"] = windows(rows, a)
        m["pass_windows"] = sum(
            w["n"] > 0 and w["wins"] * 10 >= 9 * w["n"] and w["net"] > 0
            for w in m["rolling"]
        )
        assert m["wins"] == sum(r[a + "_mtm"]["net"] > 0 for r in rows)
        key = a + "_mtm"
        m["lost_net"] = sum(r[key]["net"] for r in ref if trade_id(r) not in retained)
        m["added_net"] = sum(
            r[key]["net"] for r in rows if trade_id(r) not in reference
        )
        m["lead_net_missed_by_copy"] = sum(
            r["lead_mtm"]["net"] for r in rows if r["status"] != "filled"
        )
        m["months"] = {}
        for month in ["06", "07", "10", "11"]:
            sub = [
                r[key]["net"]
                for r in rows
                if r["date"][5:7] == month and (a == "lead" or r["status"] == "filled")
            ]
            m["months"][month] = dict(
                n=len(sub), wins=sum(x > 0 for x in sub), net=sum(sub)
            )
        m["exhausted"] = bool(m["dd_pct"] >= 100)
        if m["exhausted"]:
            m["dd_pct"] = None
        if abs(m["added_net"] - m["lost_net"] - m["delta"]) > 1e-7:
            raise ValueError("path attribution")
        summary[a] = m
    return summary


def report():
    extra = set((ROOT / "extra.txt").read_text().splitlines())
    data = []
    for f in files():
        with (OUT / (f.stem + ".json")).open() as stream:
            data.extend(dict(x, supplement=str(f) in extra) for x in json.load(stream))
    results = {}
    records = []
    for mode in ("base", "stress"):
        source = [r for r in data if r["mode"] == mode]
        for plan, kinds in PLANS.items():
            rows, empty = schedule(source, kinds)
            if plan == "trend":
                ref = rows
                print("matched", mode, reconcile(rows, mode))
            name = mode + "_" + plan
            score = evaluate(rows, ref)
            score["expired"] = empty
            legacy, _ = schedule([r for r in source if not r["supplement"]], kinds)
            score["supplement_fills"] = sum(r["supplement"] for r in rows)
            score["prior_screen_net"] = {
                a: sum(r[a + "_mtm"]["net"] for r in legacy) for a in ("lead", "copy")
            }
            results[name] = score
            print(
                name,
                empty,
                *[
                    round(score[a][k], 2) if score[a][k] != None else None
                    for a in ("lead", "copy")
                    for k in ("n", "rate", "net", "dd_pct")
                ]
            )
            for r in rows:
                records.append(
                    dict(
                        portfolio=name,
                        **{
                            k: r[k]
                            for k in (
                                "kind",
                                "symbol",
                                "date",
                                "signal",
                                "entry_ms",
                                "end_ms",
                                "side",
                                "reason",
                                "status",
                                "supplement",
                            )
                        },
                        lead=r["lead_mtm"]["net"],
                        copy=r["copy_mtm"]["net"]
                    )
                )
    d = Path("runs/passive_summary")
    d.mkdir(exist_ok=True)
    (d / "scores.json").write_text(json.dumps(results, indent=2) + "\n")
    with (d / "ledger.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


if __name__ == "__main__":
    report()
