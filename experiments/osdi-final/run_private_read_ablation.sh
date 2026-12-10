#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/../lib/common.sh"
runner="$here/../tmas-evaluation/run_micro_matrix.sh"
config=; scheduler=eevdf; cas=on; src=0; dst=2; peer=4
load_pairs=0:0,1:0,0:1,2:1,1:2,4:2,2:4,4:4,8:7,7:8
repetitions=20; hot_bytes=262144; output="$here/results/ablation-$(date +%Y%m%d-%H%M%S)"; dry=0
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --scheduler) scheduler=$2; shift 2;; --cas) cas=$2; shift 2;;
  --src) src=$2; shift 2;; --dst) dst=$2; shift 2;; --peer) peer=$2; shift 2;;
  --load-pairs) load_pairs=$2; shift 2;; --repetitions) repetitions=$2; shift 2;;
  --hot-bytes) hot_bytes=$2; shift 2;; --output) output=$2; shift 2;; --dry-run) dry=1; shift;;
  -h|--help) echo "usage: sudo $0 --config FILE [--scheduler eevdf --src N --dst N --peer N --output DIR]"; exit 0;;
  *) echo "unknown argument: $1" >&2; exit 2;; esac; done
[[ -n $config && -r $config ]] || { echo "--config FILE is required" >&2; exit 2; }
validate_cpu_triplet "$src" "$dst" "$peer"; require_same_llc "$src" "$dst"
profiles=off,progressive-0-full,progressive-1-no-memory,progressive-2-no-memory-no-coherence,progressive-3-no-memory-no-cache,progressive-4-benefit-only
args=(--config "$config" --scheduler "$scheduler" --cas "$cas" --src "$src" --dst "$dst" --peer "$peer"
  --profiles "$profiles" --modes private-read --load-pairs "$load_pairs" --repetitions "$repetitions"
  --warmup-ms 2000 --measure-ms 1000 --window-us 10000 --hot-bytes "$hot_bytes" --output "$output")
((dry)) && args+=(--dry-run)
"$runner" "${args[@]}"
((dry)) && exit 0
python3 "$here/analyze_ablation.py" "$output"
if python3 -c 'import matplotlib' 2>/dev/null; then python3 "$here/plot_ablation.py" "$output"; fi
echo "private-read ablation results: $output"
