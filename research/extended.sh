#!/usr/bin/env bash
set -euo pipefail
mkdir -p runs/extended
g++ -O3 -std=c++17 -DWINDOW=2100000 research/extract.cpp -o runs/long_extract
for f in runs/opt/*.zip; do
  out="runs/extended/$(basename "$f" .zip).bin"
  if [[ ! -e "$out" ]]; then
    printf '%s\0' "$f"
  fi
done | xargs -0 -r -P 4 -n1 bash -ec '
  set -o pipefail
  f=$1
  out="runs/extended/$(basename "$f" .zip).bin"
  unzip -p "$f" | runs/long_extract "${f%.zip}.events" > "$out.tmp"
  mv "$out.tmp" "$out"
' _
