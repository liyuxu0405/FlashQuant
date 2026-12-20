"""Run the independent scanner on archived days and compare with original event times."""

import csv
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from research.independent import run

if __name__ == "__main__":
    files = sorted(Path("runs/opt").glob("*.zip"), key=lambda f: -f.stat().st_size)
    with ProcessPoolExecutor(3) as pool:
        jobs = [(f, pool.submit(run, f)) for f in files]
        with open("runs/reconciliation.csv", "w", newline="") as out:
            w = csv.writer(out)
            w.writerow(["archive", "original", "raw", "common", "lead", "copy"])
            for f, job in jobs:
                events, rows, _ = job.result()
                ref = list(map(int, f.with_suffix(".events").read_text().split()[2:]))
                w.writerow(
                    [
                        f.name,
                        len(ref),
                        len(events),
                        len(set(ref) & set(events)),
                        sum(r["lead"] for r in rows),
                        sum(r["copy"] for r in rows),
                    ]
                )
                out.flush()
