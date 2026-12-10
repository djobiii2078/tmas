#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=0; dst=2; peer=4; reps=8
out="$here/results/cfixed-light"
while (($#)); do
  case $1 in
    --src) src=$2; shift 2;; --dst) dst=$2; shift 2;; --peer) peer=$2; shift 2;;
    --repetitions) reps=$2; shift 2;; --output) out=$2; shift 2;;
    *) echo "unknown argument: $1" >&2; exit 2;;
  esac
done
[[ ! -e $out/manifest.csv ]] || { echo "refusing to overwrite $out" >&2; exit 2; }
"$here/run_micro_matrix.sh" --scheduler eevdf --profiles off \
  --src "$src" --dst "$dst" --peer "$peer" --modes compute \
  --loads 1,2,4 --repetitions "$reps" --warmup-ms 250 --measure-ms 500 \
  --window-us 500 --hot-bytes 65536 --output "$out"
python3 "$here/analyze_kernel_migration_latency.py" "$out" "$src" "$dst"
python3 "$here/estimate_cfixed.py" "$out/kernel-migration-latencies.csv" "$out"
echo "calibrated C_fixed: $(<"$out/cfixed-ns.txt") ns"
