#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/../lib/common.sh"
src=0; dst=2; controller=4; reps=30
modes="compute private-read private-write stream"
sizes="65536 262144 1048576 4194304"; warm=1000; post_ops=1000000
out="$here/results/handoff-$(date +%Y%m%d-%H%M%S)"
while (($#)); do
  case $1 in
    --src) src=$2; shift 2;; --dst) dst=$2; shift 2;;
    --controller) controller=$2; shift 2;; --repetitions) reps=$2; shift 2;;
    --modes) modes=${2//,/ }; shift 2;; --sizes) sizes=${2//,/ }; shift 2;;
    --warm-ms) warm=$2; shift 2;; --post-ops) post_ops=$2; shift 2;;
    --output) out=$2; shift 2;;
    *) echo "unknown argument: $1" >&2; exit 2;;
  esac
done
[[ $src != "$dst" && $src != "$controller" && $dst != "$controller" ]] || exit 2
validate_cpu_triplet "$src" "$dst" "$controller"; require_same_llc "$src" "$dst"
mkdir -p "$out"
cc -O2 -pthread -Wall -Wextra "$here/migration_handoff_probe.c" -o "$out/migration_handoff_probe"
printf 'src=%s\ndst=%s\ncontroller=%s\nkernel=%s\n' "$src" "$dst" "$controller" "$(uname -r)" >"$out/design.txt"
lscpu >"$out/lscpu.txt"
: >"$out/trials.jsonl"
for rep in $(seq 1 "$reps"); do
  for mode in $modes; do
    mode_sizes=$sizes; [[ $mode == compute ]] && mode_sizes=65536
    for bytes in $mode_sizes; do
      for keepalive in 0 1; do
        "$out/migration_handoff_probe" --src "$src" --dst "$dst" \
          --controller "$controller" --mode "$mode" --bytes "$bytes" \
          --warm-ms "$warm" --post-ops "$post_ops" \
          --dst-keepalive "$keepalive" >>"$out/trials.jsonl"
      done
    done
  done
done
python3 "$here/analyze_migration_handoff.py" "$out"
echo "migration handoff results: $out"
