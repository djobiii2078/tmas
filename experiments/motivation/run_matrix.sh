#!/usr/bin/env bash
set -euo pipefail

src=${SRC_CPU:-0}; dst=${DST_CPU:-1}; peer=${PEER_CPU:-2}; secs=${SECONDS_PER_RUN:-10}
out=${OUT_DIR:-results/$(date +%Y%m%d-%H%M%S)}
mkdir -p "$out"
make

for mode in shared private; do
  for load in 0 1 2 4; do
    tag="${mode}-load${load}"
    if command -v bpftrace >/dev/null 2>&1; then
      sudo bpftrace ./trace_migrations.bt >"$out/$tag.trace.csv" & tracer=$!
    else
      tracer=
    fi
    ./cache_worksteal --src "$src" --dst "$dst" --peer "$peer" --load "$load" \
      --seconds "$secs" --mode "$mode" >"$out/$tag.workload.csv"
    if [[ -n "$tracer" ]]; then sudo kill -INT "$tracer" || true; wait "$tracer" || true; fi
  done
done
echo "results: $out"
