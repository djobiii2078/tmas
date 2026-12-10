#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
source "$here/../lib/common.sh"
eval_dir=$(cd "$here/../tmas-evaluation" && pwd)
scheduler=eevdf; cas=on; config=
src=0; dst=2; peer=4
recencies=default,0,50000,500000,2000000
nice_tries=default
modes=compute,private-read,private-write,stream,shared,false-share
load_pairs=0:0,1:0,0:1,4:2,2:4,4:4,8:7,7:8
reps=20; output="$here/results/motivation-$(date +%Y%m%d-%H%M%S)"
recency_path=; nice_path=; quick=0; dry=0; compare_tmas=0
oracle_margin_pct=1.0; decision_horizon_ms=1000; seed=2027
warmup_ms=2000; measure_ms=2000; window_us=1000; hot_bytes=262144

usage() { cat <<EOF
usage: sudo $0 --config FILE [options]
  --scheduler cfs|eevdf --cas on|off|unchanged
  --src N --dst N --peer N
  --recency-ns LIST --cache-nice-tries LIST
  --recency-path FILE --cache-nice-path FILE
  --modes LIST --load-pairs LIST --repetitions N
  --warmup-ms N --measure-ms N --window-us N --hot-bytes N
  --oracle-margin-pct PCT --decision-horizon-ms N --seed N
  --compare-tmas             add one TMAS/full block at native Linux knobs per round
  --output DIR --quick --dry-run

The v2 protocol randomizes complete policy blocks independently in every
round. Each round contains one shared forced-stay/forced-move reference,
every Linux knob pair, and optionally TMAS at native Linux knobs. Throughput
runs are trace-free; migration timing is recorded by the benchmark itself.
EOF
}
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --scheduler) scheduler=$2; shift 2;;
  --cas) cas=$2; shift 2;; --src) src=$2; shift 2;; --dst) dst=$2; shift 2;;
  --peer) peer=$2; shift 2;; --recency-ns) recencies=$2; shift 2;;
  --cache-nice-tries) nice_tries=$2; shift 2;; --recency-path) recency_path=$2; shift 2;;
  --cache-nice-path) nice_path=$2; shift 2;; --modes) modes=$2; shift 2;;
  --load-pairs) load_pairs=$2; shift 2;; --repetitions) reps=$2; shift 2;;
  --warmup-ms) warmup_ms=$2; shift 2;; --measure-ms) measure_ms=$2; shift 2;;
  --window-us) window_us=$2; shift 2;; --hot-bytes) hot_bytes=$2; shift 2;;
  --oracle-margin-pct) oracle_margin_pct=$2; shift 2;;
  --decision-horizon-ms) decision_horizon_ms=$2; shift 2;; --seed) seed=$2; shift 2;;
  --compare-tmas) compare_tmas=1; shift;; --output) output=$2; shift 2;;
  --quick) quick=1; shift;; --dry-run) dry=1; shift;;
  -h|--help) usage; exit 0;; *) echo "unknown argument: $1" >&2; usage; exit 2;;
esac; done
[[ -n $config ]] || { echo "--config is required" >&2; exit 2; }
[[ -r $config ]] || { echo "cannot read config: $config" >&2; exit 2; }
[[ $scheduler == cfs || $scheduler == eevdf ]] || { echo "motivation sweep supports cfs or eevdf" >&2; exit 2; }
validate_cpu_triplet "$src" "$dst" "$peer"; require_same_llc "$src" "$dst"
[[ $oracle_margin_pct =~ ^[0-9]+([.][0-9]+)?$ ]] || { echo "--oracle-margin-pct must be non-negative" >&2; exit 2; }
[[ $decision_horizon_ms =~ ^[1-9][0-9]*$ ]] || { echo "--decision-horizon-ms must be positive" >&2; exit 2; }
[[ $seed =~ ^[0-9]+$ ]] || { echo "--seed must be non-negative" >&2; exit 2; }
[[ $reps =~ ^[1-9][0-9]*$ ]] || { echo "--repetitions must be positive" >&2; exit 2; }
for value in "$warmup_ms" "$measure_ms" "$window_us" "$hot_bytes"; do
  [[ $value =~ ^[1-9][0-9]*$ ]] || { echo "durations and hot-bytes must be positive integers" >&2; exit 2; }
done
((quick)) && { recencies=default,0,500000; reps=2; modes=compute,private-read,false-share; load_pairs=0:0,2:1,1:2; warmup_ms=300; measure_ms=500; }

resolve_knob() {
  local explicit=$1 label=$2; shift 2
  if [[ -n $explicit ]]; then [[ -e $explicit ]] || { echo "$label path does not exist: $explicit" >&2; return 1; }; echo "$explicit"; return; fi
  local p
  for p in "$@"; do [[ -e $p ]] && { echo "$p"; return; }; done
  echo "cannot find Linux $label control; pass its exact path" >&2; return 1
}
resolve_optional_knob() {
  local explicit=$1 label=$2; shift 2
  if [[ -n $explicit ]]; then [[ -e $explicit ]] || { echo "$label path does not exist: $explicit" >&2; return 1; }; echo "$explicit"; return; fi
  local p
  for p in "$@"; do [[ -e $p ]] && { echo "$p"; return; }; done
  return 0
}

recency_path=$(resolve_knob "$recency_path" migration-recency \
  /proc/sys/kernel/sched_migration_cost_ns /proc/sys/kernel/sched_migration_cost \
  /sys/kernel/debug/sched/migration_cost_ns)
nice_path=$(resolve_optional_knob "$nice_path" cache-nice-tries \
  /proc/sys/kernel/sched_cache_nice_tries_override \
  /proc/sys/kernel/sched_cache_nice_tries /sys/kernel/debug/sched/cache_nice_tries)
[[ -r $recency_path && -w $recency_path ]] || { echo "recency knob is not readable/writable: $recency_path" >&2; exit 2; }
if [[ -n $nice_path ]]; then
  [[ -r $nice_path && -w $nice_path ]] || { echo "cache-nice knob is not readable/writable: $nice_path" >&2; exit 2; }
fi

IFS=, read -ra recency_list <<<"$recencies"; IFS=, read -ra nice_list <<<"$nice_tries"
if [[ -z $nice_path ]]; then
  for tries in "${nice_list[@]}"; do
    [[ $tries == default || $tries == topology-default ]] || {
      echo "cannot sweep cache_nice_tries=$tries without a research override" >&2; exit 2; }
  done
  nice_tries=topology-default; nice_list=(topology-default)
  echo "note: Linux does not export cache_nice_tries; retaining its topology default" >&2
fi
for recency in "${recency_list[@]}"; do
  [[ $recency == default || $recency =~ ^[0-9]+$ ]] || { echo "bad recency value: $recency" >&2; exit 2; }
done
for tries in "${nice_list[@]}"; do
  [[ $tries == default || $tries == topology-default || $tries =~ ^[0-9]+$ ]] || { echo "bad cache-nice value: $tries" >&2; exit 2; }
done

original_recency=$(<"$recency_path")
if [[ -n $nice_path ]]; then original_nice=$(<"$nice_path"); else original_nice=topology-default; fi
restore() {
  printf '%s\n' "$original_recency" >"$recency_path" 2>/dev/null || true
  [[ -z $nice_path ]] || printf '%s\n' "$original_nice" >"$nice_path" 2>/dev/null || true
}
trap restore EXIT INT TERM
[[ ! -e $output/design.txt ]] || { echo "output already contains a run: $output" >&2; exit 2; }
mkdir -p "$output"
{
  echo "schema=2"; echo "timestamp_utc=$(date -u +%FT%TZ)"; echo "kernel=$(uname -r)"
  echo "scheduler=$scheduler"; echo "cas=$cas"; echo "recency_path=$recency_path"
  echo "recency_default=$original_recency"; echo "cache_nice_path=${nice_path:-unavailable}"
  echo "cache_nice_default=$original_nice"; echo "recency_values=$recencies"
  echo "cache_nice_values=$nice_tries"; echo "modes=$modes"; echo "load_pairs=$load_pairs"
  echo "repetitions=$reps"; echo "oracle_margin_pct=$oracle_margin_pct"
  echo "decision_horizon_ms=$decision_horizon_ms"; echo "random_seed=$seed"
  echo "warmup_ms=$warmup_ms"; echo "measure_ms=$measure_ms"
  echo "window_us=$window_us"; echo "hot_bytes=$hot_bytes"
  echo "compare_tmas=$compare_tmas"
} >"$output/design.txt"

set_knobs() {
  local recency=$1 tries=$2 effective_recency effective_tries readback
  effective_recency=$recency; [[ $recency == default ]] && effective_recency=$original_recency
  effective_tries=$tries
  [[ $tries == default || $tries == topology-default ]] && effective_tries=$original_nice
  printf '%s\n' "$effective_recency" >"$recency_path"
  [[ -z $nice_path ]] || printf '%s\n' "$effective_tries" >"$nice_path"
  readback=$(<"$recency_path")
  [[ $readback == "$effective_recency" ]] || { echo "recency read-back mismatch: $effective_recency != $readback" >&2; return 1; }
  if [[ -n $nice_path ]]; then
    readback=$(<"$nice_path")
    [[ $readback == "$effective_tries" ]] || { echo "cache-nice read-back mismatch: $effective_tries != $readback" >&2; return 1; }
  fi
  effective_recency_value=$effective_recency; effective_tries_value=$effective_tries
}

blocks=(oracle)
for recency in "${recency_list[@]}"; do
  for tries in "${nice_list[@]}"; do blocks+=("linux|$recency|$tries"); done
done
((compare_tmas == 0)) || blocks+=(tmas)

run_block() {
  local rep=$1 index=$2 block=$3 round=$4 kind recency tries block_out profile placements
  IFS='|' read -r kind recency tries <<<"$block"
  case $kind in
    oracle) recency=default; tries=default; profile=off; placements=stay,move; block_out="$round/oracle";;
    linux) profile=off; placements=linux; block_out="$round/linux/recency-${recency}_cache-nice-${tries}";;
    tmas) recency=default; tries=default; profile=full; placements=linux; block_out="$round/tmas";;
    *) echo "unknown randomized block: $block" >&2; return 2;;
  esac
  if ((dry)); then
    printf '+ round=%s order=%s kind=%s recency=%s cache_nice=%s profile=%s placements=%s\n' \
      "$rep" "$index" "$kind" "$recency" "$tries" "$profile" "$placements"
    return
  fi
  set_knobs "$recency" "$tries"
  mkdir -p "$block_out"
  {
    echo "schema=2"; echo "sweep_rep=$rep"; echo "collection_index=$index"
    echo "policy_label=$kind"; echo "tmas_profile=$profile"
    echo "recency_label=$recency"; echo "recency_ns=$effective_recency_value"
    echo "cache_nice_label=$tries"; echo "cache_nice_tries=$effective_tries_value"
  } >"$block_out/policy-meta.txt"
  "$eval_dir/run_micro_matrix.sh" --config "$config" --scheduler "$scheduler" --cas "$cas" \
    --profiles "$profile" --placements "$placements" --src "$src" --dst "$dst" --peer "$peer" \
    --modes "$modes" --load-pairs "$load_pairs" --repetitions 1 \
    --warmup-ms "$warmup_ms" --measure-ms "$measure_ms" --window-us "$window_us" \
    --hot-bytes "$hot_bytes" \
    --output "$block_out" --no-diagnostic-trace
}

for rep in $(seq 1 "$reps"); do
  round=$(printf '%s/round-%03d' "$output" "$rep"); mkdir -p "$round"
  mapfile -t order < <(
    printf '%s\n' "${blocks[@]}" | python3 -c \
      'import random,sys; seed=int(sys.argv[1])+int(sys.argv[2]); a=[x.rstrip("\n") for x in sys.stdin]; random.Random(seed).shuffle(a); print("\n".join(a))' \
      "$seed" "$rep")
  printf '%s\n' "${order[@]}" >"$round/collection-order.txt"
  index=0
  for block in "${order[@]}"; do index=$((index + 1)); run_block "$rep" "$index" "$block" "$round"; done
done

if ((!dry)); then
  python3 "$here/analyze_motivation_knobs.py" "$output" "$oracle_margin_pct" "$decision_horizon_ms"
  if python3 -c 'import matplotlib' 2>/dev/null; then
    python3 "$here/plot_linux_knob_sweep.py" "$output"
    python3 "$here/plot_motivation_knobs.py" "$output"
    python3 "$here/plot_linux_vs_tmas.py" "$output"
  else
    echo "note: install matplotlib to generate motivation figures" >&2
  fi
fi
echo "Linux/TMAS heuristic sweep: $output"
