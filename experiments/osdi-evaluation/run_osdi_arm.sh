#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
metric="$here/../metric-tournament/run_metric_tournament.sh"
micro="$here/../tmas-evaluation/run_micro_matrix.sh"
phase=${1:-}; [[ -n $phase ]] && shift || true
config=; event_file=; src=0; dst=1; peer=2
output="$here/results/arm-$(date +%Y%m%d-%H%M%S)"; quick=0
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --event-file) event_file=$2; shift 2;;
  --src) src=$2; shift 2;; --dst) dst=$2; shift 2;; --peer) peer=$2; shift 2;;
  --output) output=$2; shift 2;; --quick) quick=1; shift;;
  *) echo "unknown argument: $1" >&2; exit 2;; esac; done
[[ -n $event_file && -r $event_file ]] || { echo "--event-file must name a verified Arm PMU TSV" >&2; exit 2; }
case $phase in
  signal)
    args=(--src "$src" --dst "$dst" --peer "$peer" --event-file "$event_file"
      --required-events l1d_cache_inval
      --modes 'compute private-read private-write stream read-read read-write write-write false-share cache-maint'
      --sizes '16384 65536 262144 1048576 4194304'
      --intensities '0 25 50 75 100' --loads '0 1 2 4'
      --repetitions 20 --warm-times '10 100 1000 2000'
      --output "$output/signal")
    ((quick)) && args+=(--quick)
    "$metric" "${args[@]}"
    ;;
  policy)
    [[ -n $config && -r $config ]] || { echo "policy phase requires --config FILE" >&2; exit 2; }
    args=(--config "$config" --scheduler eevdf --cas on --src "$src" --dst "$dst" --peer "$peer"
      --profiles off,full,no-private,no-coherence,no-cache,no-fixed-cost,no-memory
      --modes compute,private-read,private-write,stream,shared,false-share
      --load-pairs 0:0,1:0,2:1,4:2,4:3,4:4 --repetitions 20
      --output "$output/policy")
    ((quick)) && args+=(--quick)
    "$micro" "${args[@]}"
    ;;
  *) echo "usage: $0 signal|policy --event-file FILE [--config FILE --src N --dst N --peer N --output DIR --quick]" >&2; exit 2;;
esac
