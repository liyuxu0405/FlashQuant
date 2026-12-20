"""Build an event list from the original P ledger. Optional historical data download."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
from urllib.parse import quote
from openpyxl import load_workbook
from research.replay import market

root = Path("runs/opt")
base = "https://data.binance.vision/data/futures/um/daily/aggTrades/"


def download(path):
    if path.stem.split("-aggTrades-")[-1] >= "2026-12-14":
        raise ValueError(path)
    if path.exists():
        return
    url = base + quote(path.name.split("-")[0] + "/" + path.name)
    tmp = path.with_suffix(".tmp")
    res = subprocess.run(
        ["curl", "-fsSL", "--retry", "2", "--max-time", "180", url, "-o", tmp]
    )
    if res.returncode:
        print("failed", path, flush=True)
        return
    tmp.rename(path)
    print(path, flush=True)


def main():
    root.mkdir(parents=True, exist_ok=True)
    w = load_workbook(Path(__file__).with_name("FlashQuant_177.xlsx"), read_only=True)
    files = {}
    for r in w["逐仓"].iter_rows(min_row=4, values_only=True):
        if r[1] != "P":
            continue
        dt = datetime.strptime("2026-" + r[5], "%Y-%m-%d %H:%M:%S.%f").replace(
            tzinfo=timezone.utc
        )
        if dt.date().isoformat() != r[3] or r[3] >= "2026-12-14":
            raise ValueError(r)
        s = r[2] + "USDT"
        path = root / f"{s}-aggTrades-{r[3]}.zip"
        files.setdefault(path, []).append(int(dt.timestamp() * 1000 + 0.5))
    for path, times in files.items():
        m = market(path.name.split("-")[0])
        path.with_suffix(".events").write_text(
            f"{m.step} {m.minimum}\n" + "\n".join(map(str, sorted(times))) + "\n"
        )
    if "--download" in sys.argv:
        with ThreadPoolExecutor(6) as pool:
            list(
                pool.map(
                    download, sorted(files, key=lambda f: len(files[f]), reverse=True)
                )
            )


if __name__ == "__main__":
    main()
