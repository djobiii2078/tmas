#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
source "$here/../lib/common.sh"
config=; scheduler=eevdf; cas=on; src=0; dst=2; peer=4
recencies=default,0,50000,500000,2000000
nice_tries=default,0,1,2,4
recency_path=; nice_path=; reps=10; measure_ms=250; seed=2027
fixed_cost_ns=; quick=0; dry=0
output="$here/results/constructed-knobs-$(date +%Y%m%d-%H%M%S)"

usage() { cat <<EOF
usage: sudo $0 --config FILE [options]
  --scheduler cfs|eevdf --cas on|off|unchanged
  --src N --dst N --peer N
  --recency-ns LIST --cache-nice-tries LIST
  --recency-path FILE --cache-nice-path FILE
  --repetitions N --measure-ms N --fixed-cost-ns N --seed N
  --output DIR --quick --dry-run

Each knob cell reruns the validated bounded-request construction: a one-line
dependent read whose fixed label is stay, and a register-only request whose
fixed label is move. Cell order and placement order are randomized. Each cell
must independently pass forced-placement validation before it is summarized.
EOF
}
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --scheduler) scheduler=$2; shift 2;;
  --cas) cas=$2; shift 2;; --src) src=$2; shift 2;; --dst) dst=$2; shift 2;;
  --peer) peer=$2; shift 2;; --recency-ns) recencies=$2; shift 2;;
  --cache-nice-tries) nice_tries=$2; shift 2;;
  --recency-path) recency_path=$2; shift 2;; --cache-nice-path) nice_path=$2; shift 2;;
  --repetitions) reps=$2; shift 2;; --measure-ms) measure_ms=$2; shift 2;;
  --fixed-cost-ns) fixed_cost_ns=$2; shift 2;; --seed) seed=$2; shift 2;;
  --output) output=$2; shift 2;; --quick) quick=1; shift;; --dry-run) dry=1; shift;;
  -h|--help) usage; exit 0;; *) echo "unknown argument: $1" >&2; usage; exit 2;;
esac; done
[[ -r $config ]] || { echo "--config must name a readable file" >&2; exit 2; }
source "$config"
fixed_cost_ns=${fixed_cost_ns:-${TMAS_FIXED_COST_NS:-5000}}
validate_cpu_triplet "$src" "$dst" "$peer"; require_same_llc "$src" "$dst"
for value in "$reps" "$measure_ms" "$fixed_cost_ns" "$seed"; do
  [[ $value =~ ^[0-9]+$ ]] || { echo "numeric options must be non-negative integers" >&2; exit 2; }
done
((reps > 0 && measure_ms > 0)) || { echo "repetitions and measure time must be positive" >&2; exit 2; }
((quick)) && { recencies=default,0,500000; nice_tries=default,0,2; reps=3; }

resolve_knob() {
  local explicit=$1 label=$2; shift 2
  if [[ -n $explicit ]]; then [[ -e $explicit ]] || { echo "$label path missing: $explicit" >&2; return 1; }; echo "$explicit"; return; fi
  local path
  for path in "$@"; do [[ -e $path ]] && { echo "$path"; return; }; done
  echo "cannot find $label control; pass its exact path" >&2; return 1
}
if ! recency_path=$(resolve_knob "$recency_path" migration-recency \
  /proc/sys/kernel/sched_migration_cost_ns /proc/sys/kernel/sched_migration_cost 2>/dev/null); then
  if [[ $recencies == default ]]; then
    recency_path=
    echo "note: migration-recency is not exported; running the compile-time default only" >&2
  else
    echo "numeric --recency-ns values require the 0002 migration-cost sysctl patch and a reboot into that kernel" >&2
    exit 2
  fi
fi
nice_path=$(resolve_knob "$nice_path" cache-nice-tries \
  /proc/sys/kernel/sched_cache_nice_tries_override \
  /proc/sys/kernel/sched_cache_nice_tries)
[[ -r $nice_path && -w $nice_path ]] || {
  echo "cache-nice control must be readable and writable" >&2; exit 2; }
if [[ -n $recency_path ]]; then
  [[ -r $recency_path && -w $recency_path ]] || {
    echo "migration-recency control must be readable and writable" >&2; exit 2; }
  original_recency=$(<"$recency_path")
else
  # Linux 7.3.6 initializes sysctl_sched_migration_cost to 500000 ns. This
  # fallback is legal only for a default-only sweep and is recorded as such.
  original_recency=500000
fi
original_nice=$(<"$nice_path")
restore() {
  [[ -z $recency_path ]] || printf '%s\n' "$original_recency" >"$recency_path" 2>/dev/null || true
  printf '%s\n' "$original_nice" >"$nice_path" 2>/dev/null || true
}
trap restore EXIT INT TERM
[[ ! -e $output/design.txt ]] || { echo "output already contains a run: $output" >&2; exit 2; }
mkdir -p "$output"
{
  echo "schema=constructed-knob-sweep-v1"; echo "timestamp_utc=$(date -u +%FT%TZ)"
  echo "kernel=$(uname -r)"; echo "scheduler=$scheduler"; echo "cas=$cas"
  echo "src=$src"; echo "dst=$dst"; echo "peer=$peer"
  echo "recency_path=${recency_path:-unexported-compile-time-default}"; echo "recency_default=$original_recency"
  echo "cache_nice_path=$nice_path"; echo "cache_nice_default=$original_nice"
  echo "recency_values=$recencies"; echo "cache_nice_values=$nice_tries"
  echo "repetitions=$reps"; echo "measure_ms=$measure_ms"
  echo "fixed_cost_ns=$fixed_cost_ns"; echo "random_seed=$seed"
} >"$output/design.txt"

IFS=, read -ra recency_list <<<"$recencies"
IFS=, read -ra nice_list <<<"$nice_tries"
cells=()
for recency in "${recency_list[@]}"; do
  [[ $recency == default || $recency =~ ^[0-9]+$ ]] || { echo "bad recency: $recency" >&2; exit 2; }
  for nice in "${nice_list[@]}"; do
    [[ $nice == default || $nice =~ ^[0-9]+$ ]] || { echo "bad cache-nice value: $nice" >&2; exit 2; }
    cells+=("$recency|$nice")
  done
done
mapfile -t order < <(printf '%s\n' "${cells[@]}" | python3 -c \
  'import random,sys; a=[x.strip() for x in sys.stdin]; random.Random(int(sys.argv[1])).shuffle(a); print("\n".join(a))' "$seed")
printf '%s\n' "${order[@]}" >"$output/collection-order.txt"

index=0
for cell in "${order[@]}"; do
  index=$((index + 1)); IFS='|' read -r recency nice <<<"$cell"
  effective_recency=$recency; [[ $recency == default ]] && effective_recency=$original_recency
  effective_nice=$nice; [[ $nice == default ]] && effective_nice=$original_nice
  cell_dir="$output/recency-${recency}_cache-nice-${nice}"
  if ((dry)); then
    printf '+ cell=%s/%s recency=%s(%s) cache_nice=%s(%s) reps=%s\n' \
      "$index" "${#order[@]}" "$recency" "$effective_recency" "$nice" "$effective_nice" "$reps"
    continue
  fi
  [[ -z $recency_path ]] || printf '%s\n' "$effective_recency" >"$recency_path"
  printf '%s\n' "$effective_nice" >"$nice_path"
  [[ -z $recency_path || $(<"$recency_path") == "$effective_recency" ]] && \
    [[ $(<"$nice_path") == "$effective_nice" ]] || {
    echo "knob readback failed for $cell" >&2; exit 2; }
  mkdir -p "$cell_dir"
  {
    echo "collection_index=$index"; echo "recency_label=$recency"
    echo "recency_ns=$effective_recency"; echo "cache_nice_label=$nice"
    echo "cache_nice_tries=$effective_nice"
  } >"$cell_dir/sweep-meta.txt"
  "$here/run_constructed_oracle.sh" --config "$config" --scheduler "$scheduler" --cas "$cas" \
    --src "$src" --dst "$dst" --peer "$peer" --repetitions "$reps" \
    --measure-ms "$measure_ms" --forced-move-penalty-ns "$fixed_cost_ns" \
    --seed "$((seed + index))" --output "$cell_dir"
done

if ((!dry)); then
  python3 "$here/analyze_constructed_knob_sweep.py" "$output"
fi
echo "constructed knob sweep: $output"
