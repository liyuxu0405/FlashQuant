"""Fixed alternatives to the strength rule, with funding and event-level MTM."""

import json
import subprocess
import tempfile
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from research.independent import RAW, signals
from research.funding_check import rates
from research.replay import market
from research.regime import files
from research.confirm import execute

CACHE = Path("runs/breakout")
RULES = ("strength", "hold", "vwap", "exit3")


def filters(t, p, q, start):
    ix = t.searchsorted(start + np.array([0, 60000, 120000, 180000]), "right") - 1
    if ix[0] < 0 or t[ix[0]] != start:
        raise ValueError(start)
    ref, first, second, price = p[ix]
    if price <= ref:
        return None
    span = slice(ix[0] + 1, ix[-1] + 1)
    avg = (p[span] * q[span]).sum() / q[span].sum()
    return float(price), float(ref), bool(min(first, second) > ref), bool(price > avg)


def account(t, p, a, b, qty, slip, settlements):
    entry = p[a] * (1 + slip)
    out = p[b] * (1 - slip)
    fee = 0.0005
    net = qty * (out - entry - fee * (entry + out))
    marks = qty * (p[a : b + 1] - entry - fee * entry)
    charge = 0.0
    for ts, rate in settlements:
        if t[a] < ts <= t[b]:
            k = t.searchsorted(ts, "right") - 1
            cost = qty * p[k] * rate
            charge += cost
            marks[t.searchsorted(ts) - a :] -= cost
    # Keep the lowest value for each successive high, for exact later drawdown.
    curve = np.r_[0.0, marks, net - charge]
    peaks = np.maximum.accumulate(curve)
    indices = np.r_[0, np.flatnonzero(np.diff(peaks) > 0) + 1]
    troughs = np.minimum.reduceat(curve, indices)
    keep = troughs < peaks[indices]
    return dict(
        net=float(net - charge),
        charge=float(charge),
        high=float(peaks[-1]),
        lows=np.column_stack([peaks[indices][keep], troughs[keep]]).tolist(),
    )


def simulate(t, p, start, setup, m, settlements, mode, early):
    price, ref, _, _ = setup
    delay, slip = (500, 0.001) if mode == "base" else (1000, 0.002)
    signal = start + 180001
    i = t.searchsorted(signal + 200)
    step = float(m.step)
    hold = 1800000
    if early:
        check = t[i] + 180000
        if p[t.searchsorted(check, "right") - 1] <= ref:
            hold = 180001
    row = execute(
        t,
        p,
        signal,
        1,
        step,
        float(m.minimum),
        delay,
        slip,
        hold=hold,
        risk=0.052,
        known_price=price,
    )
    if not row:
        raise ValueError("minimum")
    if hold < 1800000 and row["reason"] == "timeout":
        row["reason"] = "exit3"
    entry = p[i] * (1 + slip)
    deadline = t[i] + hold
    move = p[i : t.searchsorted(deadline, "right")] / entry - 1
    hits = np.flatnonzero((move <= -0.052) | (move >= 0.104))
    j = t.searchsorted((t[i + hits[0]] if len(hits) else deadline) + 200)
    lots = int(100 / price / step)
    row["lead_mtm"] = account(t, p, i, j, lots * step, slip, settlements)
    row["copy_mtm"] = dict(net=0.0, charge=0.0, high=0.0, lows=[])
    if row["status"] == "filled":
        a, b = t.searchsorted([t[i] + delay, t[j] + delay])
        row["copy_mtm"] = account(t, p, a, b, (lots // 5) * step, slip, settlements)
    for key in ["lead", "copy"]:
        values = row[key + "_mtm"]
        if abs(values["net"] + values["charge"] - row[key]) > 1e-8:
            raise ValueError(key)
    return row


def build(f):
    sym, date = f.stem.split("-aggTrades-")
    if date >= "2026-12-14":
        raise ValueError(date)
    dest = CACHE / (f.stem + ".json")
    if dest.exists():
        return
    original = None
    if date[:7] != "2026-06":
        original = json.loads((Path("runs/monthly") / dest.name).read_text())
        if not original["rows"]:
            dest.write_text("[]")
            return
    with tempfile.TemporaryDirectory(dir="runs") as d:
        path = Path(d) / "raw"
        with path.open("wb") as out, subprocess.Popen(
            ["unzip", "-p", f], stdout=subprocess.PIPE
        ) as proc:
            subprocess.run(["runs/scan"], stdin=proc.stdout, stdout=out, check=True)
            if proc.wait():
                raise ValueError(f)
        data = np.memmap(path, dtype=RAW, mode="r")
        t, p, q = data["t"], data["p"], data["qty"]
        day = int(np.datetime64(date, "D").astype(int)) * 86400000
        if t[0] < day or t[-1] >= day + 86400000:
            raise ValueError(f)
        events = signals(data, sym) if original is None else original["events"]
        settlements = [x for x in rates(sym, date[:7]) if day <= x[0] < day + 86400000]
        if not settlements:
            raise ValueError("no funding " + date)
        m = market(sym)
        result = []
        for start in events:
            if start % 86400000 >= 84300000:
                continue
            setup = filters(t, p, q, start)
            if not setup:
                continue
            for mode in ["base", "stress"]:
                for early in [False, True]:
                    row = simulate(t, p, start, setup, m, settlements, mode, early)
                    result.append(
                        dict(
                            symbol=sym,
                            date=date,
                            start=start,
                            signal=start + 180001,
                            mode=mode,
                            early=early,
                            hold=setup[2],
                            vwap=setup[3],
                            **row
                        )
                    )
        if original is not None:
            before = [r for r in original["rows"] if r["variant"] == "strength"]
            after = [r for r in result if not r["early"]]
            if len(before) != len(after) or any(
                any(
                    a[k] != b[k]
                    for k in ("start", "mode", "entry_ms", "end_ms", "lead", "copy")
                )
                for a, b in zip(before, after)
            ):
                raise ValueError(f)
        dest.with_suffix(".tmp").write_text(json.dumps(result))
        dest.with_suffix(".tmp").rename(dest)
        print(f.name, len(result), flush=True)


def paths(month):
    if month in ("10", "11"):
        return files(month)
    folder = {"06": "june", "07": "july"}[month]
    return list(
        map(Path, Path("runs", folder, "manifest.txt").read_text().splitlines())
    )


if __name__ == "__main__":
    CACHE.mkdir(exist_ok=True)
    targets = [f for mo in sys.argv[1:] for f in paths(mo)]
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(build, sorted(targets, key=lambda f: -f.stat().st_size)))
