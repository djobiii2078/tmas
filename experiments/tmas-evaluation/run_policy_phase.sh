#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
source "$here/lib.sh"
policy=; output="$here/results/supported-rule"; scheduler=eevdf
extra=()
usage() { cat <<EOF
usage: sudo $0 --policy linux|old-scam|tmas [options passed to run_micro_matrix.sh]

Run one boot phase at a time. Reuse the same --output root; results are written
to ROOT/POLICY. The forced stay/move trials form the oracle and the linux
placement trial measures the selected policy.
EOF
}
while (($#)); do
  case $1 in
    --policy) policy=$2; shift 2;;
    --output) output=$2; shift 2;;
    --scheduler) scheduler=$2; shift 2;;
    -h|--help) usage; exit 0;;
    *) extra+=("$1"); shift;;
  esac
done
[[ $policy == linux || $policy == old-scam || $policy == tmas ]] || { usage >&2; exit 2; }
case $policy in
  linux) profile=off;;
  old-scam|tmas) profile=full;;
esac
abi=$(tmas_abi)
[[ $policy != old-scam || $abi == legacy || $abi == supported ]] || { echo "old-scam phase requires a legacy ABI or the supported kernel's legacy policy mode" >&2; exit 2; }
[[ $policy != tmas || $abi == supported ]] || { echo "tmas phase requires the sched_tmas_* ABI" >&2; exit 2; }
if [[ $abi == supported ]]; then
  case $policy in
    old-scam) tmas_write sched_tmas_policy 1;;
    linux|tmas) tmas_write sched_tmas_policy 0;;
  esac
fi
phase="$output/$policy"
[[ ! -e $phase/manifest.csv ]] || { echo "refusing to overwrite completed phase: $phase" >&2; exit 2; }
sudo "$here/run_micro_matrix.sh" --scheduler "$scheduler" --profiles "$profile" \
  --output "$phase" "${extra[@]}"
printf '%s\n' "$policy" >"$phase/policy-label.txt"
python3 "$here/compare_policy_phases.py" "$output" || true
if [[ -f $output/policy-performance-comparison.csv ]] && \
   python3 -c 'import matplotlib' 2>/dev/null; then
  python3 "$here/plot_results.py" "$output"
fi
