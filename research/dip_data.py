"""Cache non-trading context for the fixed dip cohort."""

import json
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote
from research.reversal import OUT, MONTHS, paths

ROOT = Path("runs/dip")
URL = "https://data.binance.vision/data/futures/um/"


def cohort():
    for month in MONTHS:
        for f in paths(month):
            rows = [
                r
                for r in json.loads((OUT / (f.stem + ".json")).read_text())
                if r["side"] == 1 and r["rule"] == "ladder"
            ]
            if rows:
                yield f, rows


def fetch(name):
    f = ROOT / name
    if f.exists():
        return
    if "metrics" in name:
        sub = "daily/metrics/" + name.split("-")[0] + "/"
    else:
        sub = "monthly/klines/BTCUSDT/1m/"
    tmp = f.with_suffix(".tmp")
    proc = subprocess.run(
        [
            "curl",
            "-fsSL",
            "--max-time",
            "50",
            "--retry",
            "1",
            URL + quote(sub + name),
            "-o",
            tmp,
        ]
    )
    if proc.returncode or not zipfile.is_zipfile(tmp):
        print("unavailable", name, flush=True)
        return
    tmp.rename(f)


if __name__ == "__main__":
    ROOT.mkdir(exist_ok=True)
    files = [f"BTCUSDT-1m-2026-{m}.zip" for m in MONTHS]
    files.extend(f.name.replace("aggTrades", "metrics") for f, _ in cohort())
    with ThreadPoolExecutor(14) as pool:
        list(pool.map(fetch, files))
    print("downloaded", sum((ROOT / f).exists() for f in files), len(files))
