"""Monthly coverage audit. Adjacent minute range is an upper bound on a 30s rise."""

import csv
import io
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import sys
from openpyxl import load_workbook
from pathlib import Path
from research.event_data import download

MONTH = "2026-10" if "--october" in sys.argv else "2026-11"
START = 1790812800000 if MONTH == "2026-10" else 1793491200000
END = 1793491200000 if MONTH == "2026-10" else 1796083200000
DIR = Path("runs/october" if MONTH == "2026-10" else "runs/extra")


def candidates(symbol, first_ms=None):
    f = DIR / f"{symbol}-1m-{MONTH}.zip"
    if not f.exists():
        url = "https://data.binance.vision/data/futures/um/monthly/klines/" + quote(
            symbol + "/1m/" + f.name
        )
        subprocess.run(
            ["curl", "-fsSL", "--retry", "2", "--max-time", "90", url, "-o", f],
            check=True,
        )
    highs = set()
    with zipfile.ZipFile(f) as z, z.open(z.namelist()[0]) as b:
        prev = None
        for row in csv.reader(io.TextIOWrapper(b)):
            if row[0] == "open_time":
                continue
            ts = int(row[0])
            if not START <= ts < END:
                raise ValueError(ts)
            day = (ts - START) // 86400000 + 1
            lo, hi = float(row[3]), float(row[2])
            if not prev and ts != (START if first_ms is None else first_ms):
                raise ValueError((symbol, ts))
            if prev and ts != prev[0] + 60000:
                raise ValueError((symbol, ts))
            if hi >= 1.04 * min(lo, prev[1] if prev and ts % 86400000 else lo):
                highs.add(f"{MONTH}-{day:02d}")
            prev = ts, lo
    if prev is None or prev[0] != END - 60000:
        raise ValueError(symbol)
    return symbol, highs


def main():
    DIR.mkdir(exist_ok=True, parents=True)
    w = load_workbook(Path(__file__).with_name("FlashQuant_177.xlsx"), read_only=True)
    excluded = {
        (r[2] + "USDT", r[3]) for r in w["逐日"].iter_rows(min_row=4, values_only=True)
    }
    symbols = sorted({f.name.split("-")[0] for f in Path("runs/opt").glob("*.events")})
    with ThreadPoolExecutor(8) as pool:
        pairs = sorted(
            (s, d)
            for s, days in pool.map(candidates, symbols)
            for d in days
            if (s, d) not in excluded
        )
        print("extra days", len(pairs), flush=True)
        files = [DIR / f"{s}-aggTrades-{d}.zip" for s, d in pairs]
        (DIR / "manifest.txt").write_text("".join(str(f) + "\n" for f in files))
        list(pool.map(download, files))


if __name__ == "__main__":
    main()
