#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
source "$here/../lib/common.sh"
runner="$here/../tmas-evaluation/run_micro_matrix.sh"
config=; scheduler=eevdf; cas=on; src=0; dst=2; peer=4
load_pairs=0:0,1:0,0:1,2:1,1:2,4:2,2:4,4:4,8:7,7:8
repetitions=20; hot_bytes=262144; margin=1
output="$here/results/opportunity-$(date +%Y%m%d-%H%M%S)"; dry=0

usage() { cat <<EOF
usage: sudo $0 --config FILE [options]
  --scheduler eevdf|cfs --cas on|off|unchanged
  --src N --dst N --peer N --load-pairs LIST
  --repetitions N --hot-bytes N --oracle-margin-pct N
  --output DIR --dry-run

Each trial creates one controlled opportunity after warming on SRC. Forced
stay and forced move provide the counterfactual work rates over the immediately
following one-second window. Linux and full TMAS are compared with that label.
EOF
}
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --scheduler) scheduler=$2; shift 2;;
  --cas) cas=$2; shift 2;; --src) src=$2; shift 2;; --dst) dst=$2; shift 2;;
  --peer) peer=$2; shift 2;; --load-pairs) load_pairs=$2; shift 2;;
  --repetitions) repetitions=$2; shift 2;; --hot-bytes) hot_bytes=$2; shift 2;;
  --oracle-margin-pct) margin=$2; shift 2;; --output) output=$2; shift 2;;
  --dry-run) dry=1; shift;; -h|--help) usage; exit 0;;
  *) echo "unknown argument: $1" >&2; usage; exit 2;; esac; done
[[ -n $config && -r $config ]] || { echo "--config FILE is required" >&2; exit 2; }
validate_cpu_triplet "$src" "$dst" "$peer"; require_same_llc "$src" "$dst"

args=(--config "$config" --scheduler "$scheduler" --cas "$cas"
  --src "$src" --dst "$dst" --peer "$peer" --profiles "off,full"
  --modes "private-read,false-share" --load-pairs "$load_pairs"
  --repetitions "$repetitions" --warmup-ms 2000 --measure-ms 1000
  --window-us 10000 --hot-bytes "$hot_bytes" --output "$output")
((dry)) && args+=(--dry-run)
"$runner" "${args[@]}"
((dry)) && exit 0
python3 "$here/analyze_opportunity_oracle.py" "$output" --margin-pct "$margin"
if python3 -c 'import matplotlib' 2>/dev/null; then
  python3 "$here/plot_opportunity_oracle.py" "$output"
fi
echo "opportunity oracle results: $output"
