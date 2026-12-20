"""Reconstruct the full input history and an executable five-second wait control."""

from concurrent.futures import ProcessPoolExecutor
import json, subprocess, tempfile
from pathlib import Path
import numpy as np
from research.dip_data import cohort
from research.reversal import signals, simulate
from research.independent import RAW
from research.funding_check import rates
from research.replay import market

OUT = Path("runs/dip_tape")


def snapshot(data, i, j):
    t, p, q, m = (data[k] for k in ("t", "p", "qty", "maker"))
    start = int(t[i])
    if j < i or t[j] > start + 5000:
        raise ValueError("invalid observation boundary")
    a = t.searchsorted(start - 5000, "right")
    b = t.searchsorted(start + 2500, "right")

    def notional(lo, hi, sell):
        return float(np.sum(p[lo:hi] * q[lo:hi] * (m[lo:hi] == sell)))

    before = notional(a, i + 1, 1)
    after = notional(i + 1, j + 1, 1)
    valid = i + 1 < b <= j
    held = valid and p[b : j + 1].min() >= p[i:b].min() and p[j] > p[i]
    # Side-balanced traded value near the observed quote, not order book depth.
    near = np.abs(p[a : i + 1] / p[i] - 1) <= 0.003
    amount = p[a : i + 1] * q[a : i + 1] * near
    thin_side = min(float(amount[m[a : i + 1] == s].sum()) for s in [0, 1])
    return dict(
        before=before,
        after=after,
        buy=notional(i + 1, j + 1, 0),
        held=bool(held),
        valid=bool(valid),
        near=thin_side,
        reference=float(p[i]),
        observed=float(p[j]),
        observed_ms=int(t[j]),
    )


def build(job):
    f, original = job
    sym, date = f.stem.split("-aggTrades-")
    if date >= "2026-12-14":
        raise ValueError(date)
    dest = OUT / (f.stem + ".json")
    day = int(np.datetime64(date, "D").astype(int)) * 86400000
    with tempfile.TemporaryDirectory(dir="runs") as tmp:
        raw = Path(tmp) / "raw"
        with raw.open("wb") as out, subprocess.Popen(
            ["unzip", "-p", f], stdout=subprocess.PIPE
        ) as proc:
            subprocess.run(["runs/dipscan"], stdin=proc.stdout, stdout=out, check=True)
            if proc.wait():
                raise ValueError(f)
        data = np.memmap(raw, dtype=RAW, mode="r")
        t = data["t"]
        if t[0] < day or t[-1] >= day + 86400000:
            raise ValueError(f)
        settle = [x for x in rates(sym, date[:7]) if day <= x[0] < day + 86400000]
        m = market(sym)
        result = []
        for start, side, i, rule in signals(data):
            if side != 1 or rule != "ladder":
                continue
            cut = start + 5000
            j = t.searchsorted(cut, "right") - 1
            features = snapshot(data, i, j)
            # Last known price at the timer, not the next trade or a stale execution.
            for mode in ("base", "stress"):
                audit, later = {}, {}
                old = simulate(
                    data, sym, m, settle, start, side, i, rule, mode, cost_log=audit
                )
                if not old:
                    continue
                wait = simulate(
                    data,
                    sym,
                    m,
                    settle,
                    start,
                    side,
                    j,
                    rule,
                    mode,
                    decision_ms=cut + 1,
                    cost_log=later,
                )
                if not wait:
                    raise ValueError("unexpected minimum")
                result.append(
                    dict(
                        start=start,
                        mode=mode,
                        features=features,
                        old=old,
                        wait=wait,
                        original_cost=audit,
                        wait_cost=later,
                    )
                )
        if [x["old"] for x in result] != original:
            raise ValueError("baseline mismatch " + str(f))
        for x in result:
            del x["old"]
        dest.write_text(json.dumps(result))
        print(f.name, len(result), flush=True)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    jobs = sorted(cohort(), key=lambda item: -item[0].stat().st_size)
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(build, jobs))
