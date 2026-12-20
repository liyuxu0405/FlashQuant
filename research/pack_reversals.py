"""Validate and package the study summaries and focused comparison ledgers."""

from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import csv
import json
import io

DEST = Path("research/results/reversal_audit.zip")


def pack():
    with ZipFile(DEST, "w", compression=ZIP_DEFLATED, compresslevel=9) as z:
        for folder in ("winrate", "reversal_stats"):
            root = Path("runs") / folder
            stats = json.loads((root / "stats.json").read_text())
            with (root / "ledger.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            for name, x in stats.items():
                if folder == "winrate":
                    mode, month, rule = name.split("_")
                    selected = [
                        r
                        for r in rows
                        if r["mode"] == mode
                        and r["rule"] == rule
                        and (month == "all" or month == r["date"][5:7])
                    ]
                else:
                    selected = [r for r in rows if r["portfolio"] == name]
                for key in ("lead", "copy"):
                    column = key if folder == "winrate" else key + "_net"
                    values = [
                        float(r[column])
                        for r in selected
                        if key == "lead" or r["status"] == "filled"
                    ]
                    if (
                        len(values) != x[key]["n"]
                        or sum(v > 0 for v in values) != x[key]["wins"]
                        or abs(sum(values) - x[key]["net"]) > 1e-7
                    ):
                        raise ValueError((name, key))
                if any(
                    int(a["end_ms"]) + 60000 > int(b["signal"])
                    for a, b in zip(selected, selected[1:])
                ):
                    raise ValueError("overlapping slot")
            z.write(root / "stats.json", folder + "/stats.json")
            if folder == "reversal_stats":
                rows = [
                    r
                    for r in rows
                    if r["portfolio"] in ("base_dip_ladder", "base_dip_two")
                ]
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
            z.writestr(folder + "/focused.csv", buf.getvalue())
            print(folder, len(stats), len(rows))


if __name__ == "__main__":
    pack()
