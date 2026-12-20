"""Public settled rates, using the latest observed trade as a mark-price proxy."""

import csv
import io
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
from pathlib import Path

ROOT = Path("runs/funding")


def rates(symbol, month):
    f = ROOT / f"{symbol}-fundingRate-{month}.zip"
    if not f.exists():
        raise FileNotFoundError(f)
    with zipfile.ZipFile(f) as z, z.open(z.namelist()[0]) as b:
        rows = list(csv.DictReader(io.TextIOWrapper(b)))
    data = [(int(r["calc_time"]), float(r["last_funding_rate"])) for r in rows]
    if not data or any(b[0] <= a[0] for a, b in zip(data, data[1:])):
        raise ValueError(f)
    return data


def fetch(pair):
    s, month = pair
    f = ROOT / f"{s}-fundingRate-{month}.zip"
    url = "https://data.binance.vision/data/futures/um/monthly/fundingRate/" + quote(
        s + "/" + f.name
    )
    if not f.exists():
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "2",
                "--max-time",
                "90",
                url,
                "-o",
                f.with_suffix(".part"),
            ],
            check=True,
        )
        f.with_suffix(".part").rename(f)
    print(f, len(rates(s, month)), flush=True)


if __name__ == "__main__":
    ROOT.mkdir(exist_ok=True)
    symbols = sorted({f.name.split("-")[0] for f in Path("runs/opt").glob("*.events")})
    with ThreadPoolExecutor(6) as pool:
        list(
            pool.map(
                fetch,
                [(s, "2026-" + m) for m in ["07", "10", "11", "06"] for s in symbols],
            )
        )
