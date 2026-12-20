#!/usr/bin/env bash
set -euo pipefail
g++ -O3 -std=c++17 research/extract.cpp -o runs/extract
for f in runs/opt/*.zip; do
  out="${f%.zip}.bin"
  if [[ ! -e "$out" ]]; then
    unzip -p "$f" | runs/extract "${f%.zip}.events" > "$out.tmp"
    mv "$out.tmp" "$out"
  fi
done
# One signal straddles midnight. Also retain the first four minutes of Nov 30.
f=runs/opt/FIGHTUSDT-aggTrades-2026-11-30
if [[ -f "$f.zip" && ! -e "$f.tail" ]]; then
  unzip -p "$f.zip" | runs/extract "$f.events" 1795996800000 > "$f.tail.tmp"
  mv "$f.tail.tmp" "$f.tail"
fi
