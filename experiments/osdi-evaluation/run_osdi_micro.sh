#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); eval_dir=$(cd "$here/../tmas-evaluation" && pwd)
source "$here/../lib/common.sh"
phase=${1:-}; [[ -n $phase ]] && shift || true
config=; src=0; dst=2; peer=4; schedulers=eevdf
output="$here/results/policy-$(date +%Y%m%d-%H%M%S)"; quick=0
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --src) src=$2; shift 2;; --dst) dst=$2; shift 2;;
  --peer) peer=$2; shift 2;; --schedulers) schedulers=$2; shift 2;; --output) output=$2; shift 2;;
  --quick) quick=1; shift;; *) echo "unknown argument: $1" >&2; exit 2;; esac; done
[[ -n $config && -r $config ]] || { echo "--config FILE is required" >&2; exit 2; }
validate_cpu_triplet "$src" "$dst" "$peer"; require_same_llc "$src" "$dst"
common=(--config "$config" --src "$src" --dst "$dst" --peer "$peer")
case $phase in
  preflight)
    command -v trace-cmd >/dev/null; command -v python3 >/dev/null
    test -d /sys/kernel/tracing/events/sched || test -d /sys/kernel/debug/tracing/events/sched
    "$eval_dir/run_micro_matrix.sh" "${common[@]}" --scheduler eevdf --cas on --profiles off --output "$output/preflight" --dry-run
    ;;
  matrix)
    IFS=, read -ra list <<<"$schedulers"
    profiles=off,full,no-private,no-coherence,no-cache,no-fixed-cost,no-memory,block-memory,memory-1,memory-3,memory-5,memory-10,wakeup-only,load-balance-only
    for scheduler in "${list[@]}"; do
      cas=on; [[ $scheduler == scx_* ]] && cas=unchanged
      args=("${common[@]}" --scheduler "$scheduler" --cas "$cas" --profiles "$profiles" \
        --modes compute,private-read,private-write,stream,shared,false-share \
        --load-pairs 0:0,1:0,2:1,4:2,4:3,4:4,6:5,8:7 --repetitions 20 \
        --output "$output/$scheduler")
      ((quick)) && args+=(--quick)
      "$eval_dir/run_micro_matrix.sh" "${args[@]}"
    done
    ;;
  *) echo "usage: $0 preflight|matrix --config FILE [--src N --dst N --peer N --schedulers LIST --output DIR --quick]" >&2; exit 2;;
esac
