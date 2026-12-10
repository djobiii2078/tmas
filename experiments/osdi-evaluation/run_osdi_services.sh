#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); runner="$here/../tmas-evaluation/run_service_matrix.sh"
config=; schedulers=eevdf,scx_lavd,scx_pandemonium; profiles=off,full
output="$here/results/services-$(date +%Y%m%d-%H%M%S)"; dry=0; quick=0
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --schedulers) schedulers=$2; shift 2;; --profiles) profiles=$2; shift 2;;
  --output) output=$2; shift 2;; --dry-run) dry=1; shift;; --quick) quick=1; shift;;
  *) echo "unknown argument: $1" >&2; exit 2;; esac; done
[[ -n $config && -r $config ]] || { echo "--config FILE is required" >&2; exit 2; }
args=(--config "$config" --schedulers "$schedulers" --cas on --profiles "$profiles"
  --services redis,memcached --drivers memtier,ycsb --clients 1,10,100 --threads 4
  --pipelines 1,10,100 --background-loads 0,28,50,71,100 --seconds 60
  --repetitions 10 --output "$output")
((dry)) && args+=(--dry-run); ((quick)) && args+=(--quick)
exec "$runner" "${args[@]}"
