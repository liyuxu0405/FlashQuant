"""Check filled prices and compute peak-to-trough DD on every observed trade."""

import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import csv
import json
import subprocess
import tempfile
import numpy as np
from research.independent import RAW
from research.replay import market
from research.score import one_slot
from research.regime import files


def check(job):
    path, trades = job
    out = []
    with tempfile.TemporaryDirectory(dir="runs") as tmp:
        raw = Path(tmp) / "prices"
        with raw.open("wb") as f, subprocess.Popen(
            ["unzip", "-p", path], stdout=subprocess.PIPE
        ) as proc:
            subprocess.run(["runs/scan"], stdin=proc.stdout, stdout=f, check=True)
            if proc.wait():
                raise ValueError(path)
        data = np.memmap(raw, dtype=RAW, mode="r")
        t, p = data["t"], data["p"]
        for r in trades:
            side = int(r["side"])
            delay, slip = (500, 0.001) if r["mode"] == "base" else (1000, 0.002)
            i = t.searchsorted(int(r["signal"]) + 200)
            if t[i] != int(r["entry_ms"]):
                raise ValueError(r)
            # The follower's first delayed tick can be sparse. Recover the actual lead exit.
            px = p[i] * (1 + side * slip)
            deadline = t[i] + 1800000
            changes = (p[i : t.searchsorted(deadline, "right")] / px - 1) * side
            hit = np.flatnonzero((changes <= -0.052) | (changes >= 0.104))
            j = t.searchsorted((t[i + hit[0]] if len(hit) else deadline) + 200)
            step = float(market(r["symbol"]).step)
            lots = int(100 / p[t.searchsorted(int(r["signal"])) - 1] / step)
            for account in ["lead", "copy"]:
                if account == "copy" and r["status"] != "filled":
                    continue
                if account == "lead":
                    a, b, n = i, j, lots
                else:
                    a, b, n = (
                        t.searchsorted(t[i] + delay),
                        t.searchsorted(t[j] + delay),
                        lots // 5,
                    )
                entry = p[a] * (1 + side * slip)
                exit_px = p[b] * (1 - side * slip)
                expected = (
                    n * step * (side * (exit_px - entry) - 0.0005 * (entry + exit_px))
                )
                if not np.isclose(expected, float(r[account]), atol=1e-9, rtol=1e-9):
                    raise ValueError(r)
                pnl = (side * (p[a : b + 1] - entry) - 0.0005 * entry) * n * step
                curve = np.r_[0.0, pnl, expected] + r[account + "_capital"]
                dd = (1 - curve / np.maximum.accumulate(curve)).max()
                out.append(
                    (
                        r["mode"],
                        r["variant"],
                        account,
                        int(r["signal"]),
                        float(curve.max()),
                        float(curve.min()),
                        float(dd),
                    )
                )
    return out


if __name__ == "__main__":
    july = "--july" in sys.argv
    with open("runs/july.csv" if july else "runs/directions.csv") as f:
        rows = list(csv.DictReader(f))
    groups = defaultdict(list)
    paths = {f.stem: f for month in ("10", "11") for f in files(month)}
    if july:
        paths = {f.stem: f for f in Path("runs/july").glob("*aggTrades*.zip")}
    for mode in ("base", "stress"):
        for name in ("aligned", "strength"):
            capital = {"lead": 1000.0, "copy": 200.0}
            for row in one_slot(
                r for r in rows if r["mode"] == mode and r["variant"] == name
            ):
                for account in capital:
                    row[account + "_capital"] = capital[account]
                    capital[account] += float(row[account])
                groups[paths[row["symbol"] + "-aggTrades-" + row["date"]]].append(row)
    peaks, worst = {}, {}
    with ProcessPoolExecutor(4) as pool:
        pieces = pool.map(
            check, sorted(groups.items(), key=lambda v: -v[0].stat().st_size)
        )
        for mode, name, account, ts, hi, lo, dd in sorted(
            x for piece in pieces for x in piece
        ):
            key = "_".join([mode, name, account])
            peak = peaks.get(key, 1000 if account == "lead" else 200)
            worst[key] = max(worst.get(key, 0), 1 - lo / peak, dd)
            peaks[key] = max(peak, hi)
    print(worst)
    Path("runs/july_mtm.json" if july else "runs/mtm.json").write_text(
        json.dumps(worst, indent=2) + "\n"
    )
