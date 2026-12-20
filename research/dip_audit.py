"""Validate portfolio totals; package all summaries and the liquidity ledger."""

from datetime import date, timedelta
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import csv, io, json


def run():
    d = Path("runs/dip_results")
    results = json.loads((d / "stats.json").read_text())["results"]
    with (d / "ledger.csv").open() as f:
        rows = list(csv.DictReader(f))
    for name, x in results.items():
        group = [r for r in rows if r["portfolio"] == name]
        if any(
            int(a["end_ms"]) + 60000 > int(b["signal"])
            for a, b in zip(group, group[1:])
        ):
            raise ValueError("slot overlap")
        for a in ("lead", "copy"):
            pnl = [float(r[a]) for r in group if a == "lead" or int(r["copies"])]
            if (
                len(pnl) != x[a]["n"]
                or sum(v > 0 for v in pnl) != x[a]["wins"]
                or abs(sum(pnl) - x[a]["net"]) > 1e-7
            ):
                raise ValueError(name)
    focus = [r for r in rows if r["portfolio"].endswith("_liquidity")]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(focus)
    windows = []
    for mode in ("base", "stress"):
        for month in (6, 10):
            for i in range(32):
                day = date(2026, month, 1) + timedelta(days=i)
                last = day + timedelta(days=29)
                sub = [
                    x
                    for x in focus
                    if x["portfolio"] == mode + "_liquidity"
                    and str(day) <= x["date"] <= str(last)
                ]
                result = dict(mode=mode, first=str(day), last=str(last))
                for a in ("lead", "copy"):
                    pnls = [float(r[a]) for r in sub if a == "lead" or int(r["copies"])]
                    result[a] = dict(
                        n=len(pnls), wins=sum(v > 0 for v in pnls), net=sum(pnls)
                    )
                windows.append(result)
    with ZipFile(
        "research/results/dip_check.zip", "w", compression=ZIP_DEFLATED, compresslevel=9
    ) as z:
        z.write(d / "stats.json", "stats.json")
        z.writestr("liquidity.csv", buf.getvalue())
        z.writestr("windows.json", json.dumps(windows, indent=2))
    print(len(results), len(rows), len(focus), len(windows))


if __name__ == "__main__":
    run()
