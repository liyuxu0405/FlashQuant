"""Conditional replay on archived P first-fills. No order routing."""

import csv
from pathlib import Path
from collections import Counter
import numpy as np

ROOT = Path("runs/opt")
DT = [("t", "=i8"), ("p", "=f8")]
VARIANTS = {"breakdown": -1, "breakout": 1, "rejection": -1}


def decision(name, t, p, start):
    # Reference is the last print in the trigger millisecond, known from t+1.
    k = t.searchsorted(start, "right")
    if not k or t[k - 1] != start:
        raise ValueError(f"P timestamp not found: {start}")
    ref = p[k - 1]
    end = t.searchsorted(start + 30000, "right")
    if name == "rejection":
        if p[:end].max() >= ref * 1.026 and p[end - 1] < ref:
            return start + 30001
        return None
    side = VARIANTS[name]
    good = (p[k:end] / ref - 1) * side >= 0.013
    # First observed print still above/below threshold after two unbroken seconds.
    runs = np.flatnonzero(np.diff(np.r_[False, good, False])).reshape(-1, 2)
    for a, b in runs:
        if t[k + b - 1] - t[k + a] >= 2000:
            return int(t[t.searchsorted(t[k + a] + 2000)])
    return None


def execute(
    t,
    p,
    signal,
    side,
    step,
    minimum,
    delay=500,
    slip=0.001,
    hold=180000,
    risk=0.026,
    known_price=None,
):
    def at(ms):
        i = t.searchsorted(ms)
        if i == len(t):
            raise ValueError(f"missing execution at {ms}")
        return i

    i = at(signal + 200)
    entry = p[i] * (1 + side * slip)
    # Legacy conditional studies used a fixed quote amount. Month runs size at decision.
    lots = int(100 / (entry if known_price is None else known_price) / step)
    if lots * step * entry < minimum:
        return None
    deadline = t[i] + hold
    stop = t.searchsorted(deadline, "right")
    move = (p[i:stop] / entry - 1) * side
    hit = np.flatnonzero((move <= -risk) | (move >= 2 * risk))
    if len(hit):
        trigger = t[i + hit[0]]
        reason = "stop" if move[hit[0]] < 0 else "target"
    else:
        trigger, reason = deadline, "timeout"
    j = at(trigger + 200)
    exit_price = p[j] * (1 - side * slip)

    def net(n, a, b):
        return n * step * ((b - a) * side - 0.0005 * (a + b))

    lead = net(lots, entry, exit_price)
    ci = at(t[i] + delay)
    ce = p[ci] * (1 + side * slip)
    size = lots // 5
    status = "filled"
    if size * step * ce < minimum:
        status = "minimum"
    elif (ce / entry - 1) * side > 0.003:
        status = "slip"
    follower = 0.0
    done = int(t[j] + delay)
    if status == "filled":
        cj = at(done)
        done = int(t[cj])
        follower = net(size, ce, p[cj] * (1 - side * slip))
    return dict(
        entry_ms=int(t[i]),
        end_ms=done,
        reason=reason,
        lead=lead,
        copy=follower,
        status=status,
    )


def simulate(root=ROOT, delay=500, slip=0.001):
    rows = []
    files = sorted(root.glob("*.events"))
    counts = Counter()
    for f in files:
        symbol, date = f.stem.split("-aggTrades-")
        if date >= "2026-12-14":
            raise ValueError(date)
        step, minimum, *times = f.read_text().split()
        data = np.fromfile(f.with_suffix(".bin"), dtype=DT)
        if symbol == "FIGHTUSDT" and date == "2026-11-29":
            data = np.concatenate(
                [
                    data,
                    np.fromfile(root / "FIGHTUSDT-aggTrades-2026-11-30.tail", dtype=DT),
                ]
            )
        if np.any(np.diff(data["t"]) < 0) or data["t"].max() >= 1797177600000:
            raise ValueError(f)
        free = Counter()
        for start in map(int, times):
            counts["events"] += 1
            lo, hi = data["t"].searchsorted([start, start + 240001])
            t, p = data["t"][lo:hi], data["p"][lo:hi]
            for name, side in VARIANTS.items():
                if start < free[name]:
                    counts[name + "_busy"] += 1
                    continue
                when = decision(name, t, p, start)
                if when is None:
                    continue
                trade = execute(
                    t, p, when, side, float(step), float(minimum), delay, slip
                )
                if trade:
                    free[name] = trade["end_ms"] + 60000
                    rows.append(
                        dict(
                            symbol=symbol,
                            date=date,
                            variant=name,
                            start=start,
                            signal=when,
                            **trade,
                        )
                    )
    if len(files) != 83 or counts["events"] != 752:
        raise ValueError(counts)
    return rows


def stats(rows, variants=VARIANTS):
    for name in variants:
        a = [r for r in rows if r["variant"] == name]
        for period, sub in [
            ("all", a),
            ("early", [r for r in a if r["date"] < "2026-11-01"]),
            ("late", [r for r in a if r["date"] >= "2026-11-01"]),
        ]:
            lead = [r["lead"] for r in sub]
            copy = [r["copy"] for r in sub if r["status"] == "filled"]
            print(
                name,
                period,
                len(lead),
                sum(x > 0 for x in lead),
                round(sum(lead), 3),
                len(copy),
                sum(x > 0 for x in copy),
                round(sum(copy), 3),
                round(sum(copy) - max(copy, default=0), 3),
            )


if __name__ == "__main__":
    for label, delay, slip in [("base", 500, 0.001), ("stress", 1000, 0.002)]:
        rows = simulate(delay=delay, slip=slip)
        with open(ROOT.parent / f"{label}.csv", "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(label)
        stats(rows)
