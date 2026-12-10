#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/../lib/common.sh"
runner="$here/../metric-tournament/run_metric_tournament.sh"
src=0; dst=2; peer=4; event_file=; repetitions=20
sizes='16384 65536 262144 1048576 4194304 16777216'; loads='0 1 2 4 6 8'; intensities='0 25 50 75 100'
output="$here/results/metrics-$(date +%Y%m%d-%H%M%S)"; dry=0; preflight=0
while (($#)); do case $1 in
  --src) src=$2; shift 2;; --dst) dst=$2; shift 2;; --peer) peer=$2; shift 2;;
  --event-file) event_file=$2; shift 2;; --repetitions) repetitions=$2; shift 2;;
  --sizes) sizes=$2; shift 2;; --loads) loads=$2; shift 2;; --intensities) intensities=$2; shift 2;;
  --output) output=$2; shift 2;; --dry-run) dry=1; shift;; --preflight-only) preflight=1; shift;;
  -h|--help) echo "usage: sudo $0 --src N --dst N --peer N [--event-file FILE --output DIR]"; exit 0;;
  *) echo "unknown argument: $1" >&2; exit 2;; esac; done
validate_cpu_triplet "$src" "$dst" "$peer"; require_same_llc "$src" "$dst"
args=(--src "$src" --dst "$dst" --peer "$peer" --repetitions "$repetitions"
  --required-events "l1_replacement,l2_demand_hit,xsnp_hitm"
  --modes 'compute private-read private-write stream read-read read-write write-write false-share'
  --sizes "$sizes" --loads "$loads" --intensities "$intensities"
  --warm-times '10 100 1000 2000' --pre-ms 5 --post-ops 1000000 --output "$output")
[[ -z $event_file ]] || args+=(--event-file "$event_file")
((dry)) && args+=(--dry-run)
((preflight)) && args+=(--preflight-only)
exec "$runner" "${args[@]}"
