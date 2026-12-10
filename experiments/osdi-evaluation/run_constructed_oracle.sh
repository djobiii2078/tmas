#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
source "$here/../lib/common.sh"
eval_dir=$(cd "$here/../tmas-evaluation" && pwd)
config=; scheduler=eevdf; cas=on; src=0; dst=2; peer=4
reps=30; warmup_ms=100; measure_ms=250; horizon_ms=10
stay_pair=1:0; move_pair=2:0; stay_bytes=64; matrix_bytes=64
stay_ops=1024; move_ops=16777216
stay_target_nice=-5; stay_load_nice=19
move_target_nice=0; move_load_nice=0
margin_pct=1; seed=2027; quick=0; dry=0
forced_move_penalty_ns=
balance_delay_ns=0
decision_setup_ns=1000000
output="$here/results/constructed-oracle-$(date +%Y%m%d-%H%M%S)"

usage() { cat <<EOF
usage: sudo $0 --config FILE [options]
  --scheduler cfs|eevdf --cas on|off|unchanged
  --src N --dst N --peer N
  --stay-load-pair SRC:DST --move-load-pair SRC:DST
  --stay-bytes N --stay-ops N --move-ops N
  --stay-target-nice N --stay-load-nice N
  --move-target-nice N --move-load-nice N
  --repetitions N --warmup-ms N --measure-ms N
  --decision-horizon-ms N --validation-margin-pct PCT --seed N
  --forced-move-penalty-ns N  calibrated kernel C_fixed (default: config value)
  --balance-delay-ns N         new-idle trigger delay (default: 0)
  --decision-setup-ns N        admission window before timed work (default: 1000000)
  --output DIR --quick --dry-run

The expected actions are fixed before collection: l1-dependent=stay and
matrix-2x2=move. Pin, native Linux, and full TMAS are scored against those
labels. Forced placement is collected only to validate the construction.
EOF
}
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --scheduler) scheduler=$2; shift 2;;
  --cas) cas=$2; shift 2;; --src) src=$2; shift 2;; --dst) dst=$2; shift 2;;
  --peer) peer=$2; shift 2;; --stay-load-pair) stay_pair=$2; shift 2;;
  --move-load-pair) move_pair=$2; shift 2;; --stay-bytes) stay_bytes=$2; shift 2;;
  --stay-ops) stay_ops=$2; shift 2;; --move-ops) move_ops=$2; shift 2;;
  --stay-target-nice) stay_target_nice=$2; shift 2;;
  --stay-load-nice) stay_load_nice=$2; shift 2;;
  --move-target-nice) move_target_nice=$2; shift 2;;
  --move-load-nice) move_load_nice=$2; shift 2;;
  --repetitions) reps=$2; shift 2;; --warmup-ms) warmup_ms=$2; shift 2;;
  --measure-ms) measure_ms=$2; shift 2;; --decision-horizon-ms) horizon_ms=$2; shift 2;;
  --validation-margin-pct) margin_pct=$2; shift 2;; --seed) seed=$2; shift 2;;
  --forced-move-penalty-ns) forced_move_penalty_ns=$2; shift 2;;
  --balance-delay-ns) balance_delay_ns=$2; shift 2;;
  --decision-setup-ns) decision_setup_ns=$2; shift 2;;
  --output) output=$2; shift 2;; --quick) quick=1; shift;; --dry-run) dry=1; shift;;
  -h|--help) usage; exit 0;; *) echo "unknown argument: $1" >&2; usage; exit 2;;
esac; done
[[ -n $config && -r $config ]] || { echo "--config must name a readable file" >&2; exit 2; }
source "$config"
forced_move_penalty_ns=${forced_move_penalty_ns:-${TMAS_FIXED_COST_NS:-5000}}
[[ $scheduler == cfs || $scheduler == eevdf ]] || { echo "scheduler must be cfs or eevdf" >&2; exit 2; }
validate_cpu_triplet "$src" "$dst" "$peer"; require_same_llc "$src" "$dst"
[[ $stay_pair =~ ^[0-9]+:[0-9]+$ && $move_pair =~ ^[0-9]+:[0-9]+$ ]] || {
  echo "load pairs must be SRC:DST" >&2; exit 2; }
[[ ${stay_pair#*:} == 0 && ${move_pair#*:} == 0 ]] || {
  echo "constructed opportunities require destination load 0 so dst can become newly idle" >&2; exit 2; }
for value in "$reps" "$warmup_ms" "$measure_ms" "$horizon_ms" "$stay_bytes" "$stay_ops" "$move_ops" "$forced_move_penalty_ns" "$balance_delay_ns" "$decision_setup_ns" "$seed"; do
  [[ $value =~ ^[0-9]+$ ]] || { echo "numeric options must be non-negative integers" >&2; exit 2; }
done
((reps > 0 && warmup_ms > 0 && measure_ms > 0 && horizon_ms > 0 && stay_bytes >= 16 && stay_ops > 0 && move_ops > 0)) || {
  echo "durations/repetitions must be positive and stay-bytes >= 16" >&2; exit 2; }
for nice in "$stay_target_nice" "$stay_load_nice" "$move_target_nice" "$move_load_nice"; do
  [[ $nice =~ ^-?[0-9]+$ ]] && ((nice >= -20 && nice <= 19)) || {
    echo "nice values must be in -20..19" >&2; exit 2; }
done
((quick)) && { reps=3; warmup_ms=30; measure_ms=250; horizon_ms=5; }
[[ ! -e $output/design.txt ]] || { echo "output already contains a run: $output" >&2; exit 2; }
mkdir -p "$output"
{
  echo "schema=constructed-oracle-v2"; echo "timestamp_utc=$(date -u +%FT%TZ)"
  echo "kernel=$(uname -r)"; echo "scheduler=$scheduler"; echo "cas=$cas"
  echo "src=$src"; echo "dst=$dst"; echo "peer=$peer"; echo "repetitions=$reps"
  echo "warmup_ms=$warmup_ms"; echo "measure_ms=$measure_ms"
  echo "decision_horizon_ms=$horizon_ms"; echo "validation_margin_pct=$margin_pct"
  echo "forced_move_penalty_ns=$forced_move_penalty_ns"
  echo "balance_delay_ns=$balance_delay_ns"
  echo "decision_setup_ns=$decision_setup_ns"
  echo "stay_mode=l1-dependent"; echo "stay_expected_action=stay"
  echo "stay_load_pair=$stay_pair"; echo "stay_bytes=$stay_bytes"; echo "stay_ops=$stay_ops"
  echo "stay_target_nice=$stay_target_nice"; echo "stay_load_nice=$stay_load_nice"
  echo "move_mode=matrix-2x2"; echo "move_expected_action=move"
  echo "move_load_pair=$move_pair"; echo "move_bytes=$matrix_bytes"; echo "move_ops=$move_ops"
  echo "move_target_nice=$move_target_nice"; echo "move_load_nice=$move_load_nice"
  echo "random_seed=$seed"
} >"$output/design.txt"

blocks=(stay-pin stay-forced-move stay-linux stay-tmas
        move-pin move-forced-move move-linux move-tmas)

# Repositories copied with preserved or skewed timestamps can leave the
# checked-in benchmark binary newer than its source.  A normal `make` then
# reports "up to date" even though the binary predates these oracle modes.
# Force this small standalone benchmark to rebuild once, and reject an old
# binary before creating any trial data.
if ((!dry)); then
  make -B -C "$here/../motivation" cache_opportunity
  benchmark="$here/../motivation/cache_opportunity"
  benchmark_usage=$("$benchmark" --help 2>&1 || true)
  [[ $benchmark_usage == *l1-dependent* && $benchmark_usage == *matrix-2x2* ]] || {
    echo "rebuilt cache_opportunity does not advertise constructed-oracle modes" >&2
    echo "expected l1-dependent and matrix-2x2 in: $benchmark" >&2
    exit 2
  }
fi

run_block() {
  local rep=$1 index=$2 block=$3 round=$4 scenario=${block%%-*} policy=${block#*-}
  local mode pair bytes expected profile placement block_out target_ops target_nice load_nice
  if [[ $scenario == stay ]]; then
    mode=l1-dependent; pair=$stay_pair; bytes=$stay_bytes; expected=stay
    target_ops=$stay_ops; target_nice=$stay_target_nice; load_nice=$stay_load_nice
  else
    mode=matrix-2x2; pair=$move_pair; bytes=$matrix_bytes; expected=move
    target_ops=$move_ops; target_nice=$move_target_nice; load_nice=$move_load_nice
  fi
  case $policy in
    pin) profile=off; placement=stay;;
    forced-move) profile=off; placement=move;;
    linux) profile=off; placement=linux;;
    tmas) profile=full; placement=linux;;
    *) echo "unknown policy: $policy" >&2; return 2;;
  esac
  block_out="$round/$block"
  if ((dry)); then
    printf '+ rep=%s order=%s scenario=%s policy=%s mode=%s pair=%s profile=%s placement=%s ops=%s target_nice=%s load_nice=%s\n' \
      "$rep" "$index" "$scenario" "$policy" "$mode" "$pair" "$profile" "$placement" "$target_ops" "$target_nice" "$load_nice"
    return
  fi
  mkdir -p "$block_out"
  {
    echo "sweep_rep=$rep"; echo "collection_index=$index"; echo "scenario=$scenario"
    echo "policy=$policy"; echo "expected_action=$expected"; echo "mode=$mode"
    echo "load_pair=$pair"; echo "hot_bytes=$bytes"; echo "target_ops=$target_ops"
    echo "target_nice=$target_nice"; echo "load_nice=$load_nice"
  } >"$block_out/constructed-meta.txt"
  "$eval_dir/run_micro_matrix.sh" --config "$config" --scheduler "$scheduler" --cas "$cas" \
    --profiles "$profile" --placements "$placement" --src "$src" --dst "$dst" --peer "$peer" \
    --modes "$mode" --load-pairs "$pair" --repetitions 1 \
    --warmup-ms "$warmup_ms" --measure-ms "$measure_ms" --window-us 100 \
    --hot-bytes "$bytes" --target-ops "$target_ops" \
    --target-nice "$target_nice" --load-nice "$load_nice" \
    --balance-delay-ns "$balance_delay_ns" \
    --decision-setup-ns "$decision_setup_ns" \
    --balance-trigger --output "$block_out"
}

for rep in $(seq 1 "$reps"); do
  round=$(printf '%s/round-%03d' "$output" "$rep"); mkdir -p "$round"
  mapfile -t order < <(printf '%s\n' "${blocks[@]}" | python3 -c \
    'import random,sys; a=[x.strip() for x in sys.stdin]; random.Random(int(sys.argv[1])+int(sys.argv[2])).shuffle(a); print("\n".join(a))' \
    "$seed" "$rep")
  printf '%s\n' "${order[@]}" >"$round/collection-order.txt"
  index=0
  for block in "${order[@]}"; do index=$((index + 1)); run_block "$rep" "$index" "$block" "$round"; done
done
if ((!dry)); then
  python3 "$here/analyze_constructed_oracle.py" "$output"
  if python3 -c 'import matplotlib' 2>/dev/null; then
    python3 "$here/plot_constructed_oracle.py" "$output"
    python3 "$here/plot_constructed_paper.py" "$output"
  fi
fi
echo "constructed-oracle results: $output"
