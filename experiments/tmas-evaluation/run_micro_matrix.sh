#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/lib.sh"

scheduler=eevdf; cas=unchanged; profiles=off,full,no-cache,no-fixed-cost,no-memory,block-memory,memory-1,memory-3,memory-5,memory-10
src=0; dst=1; peer=2
load_pairs=0:0,1:0,2:1,4:2,4:3,4:4,6:5,8:7; legacy_loads=
modes=compute,private-read,private-write,stream,shared,false-share
placements=stay,move,linux
reps=10; warmup=2000; measure=2000; window=1000; hot_bytes=262144
target_ops=0; target_nice=0; load_nice=0; balance_delay_ns=50000; decision_setup_ns=0
out="$here/results/micro-$(date +%Y%m%d-%H%M%S)"; config=; dry=0; diagnostic_trace=1
balance_trigger=0
usage() {
  cat <<EOF
usage: $0 [options]
  --scheduler cfs|eevdf|scx_lavd|scx_pandemonium
  --cas on|off|unchanged       Linux cache-aware scheduling state/label
  --profiles LIST              off, full, or names from profiles.tsv
  --src N --dst N --peer N     distinct CPUs (src and dst should share LLC)
  --load-pairs LIST            comma-separated SRC:DST load pairs
  --loads LIST                 legacy source loads; equivalent to N:0 pairs
  --modes LIST                 comma-separated workload modes
  --placements LIST            stay,move,linux or a subset
  --repetitions N --warmup-ms N --measure-ms N --window-us N
  --hot-bytes N --output DIR --config FILE --quick --dry-run
  --target-ops N --target-nice -20..19 --load-nice -20..19
  --balance-delay-ns N       delay before destination becomes idle (default 50000)
  --decision-setup-ns N      pre-measurement admission window (default 0)
  --balance-trigger           queue target on src, then make dst newly idle
  --no-diagnostic-trace        skip the separate traced policy replay
EOF
}
while (($#)); do
  case $1 in
    --scheduler) scheduler=$2; shift 2;; --cas) cas=$2; shift 2;;
    --profiles) profiles=$2; shift 2;; --src) src=$2; shift 2;; --dst) dst=$2; shift 2;; --peer) peer=$2; shift 2;;
    --load-pairs) load_pairs=$2; legacy_loads=; shift 2;;
    --loads) legacy_loads=$2; shift 2;;
    --modes) modes=$2; shift 2;; --placements) placements=$2; shift 2;;
    --repetitions) reps=$2; shift 2;;
    --warmup-ms) warmup=$2; shift 2;; --measure-ms) measure=$2; shift 2;; --window-us) window=$2; shift 2;;
    --hot-bytes) hot_bytes=$2; shift 2;; --output) out=$2; shift 2;; --config) config=$2; shift 2;;
    --target-ops) target_ops=$2; shift 2;; --target-nice) target_nice=$2; shift 2;;
    --load-nice) load_nice=$2; shift 2;;
    --balance-delay-ns) balance_delay_ns=$2; shift 2;;
    --decision-setup-ns) decision_setup_ns=$2; shift 2;;
    --balance-trigger) balance_trigger=1; shift;;
    --quick) reps=2; warmup=300; measure=500; load_pairs=0:0,2:1,4:3; legacy_loads=; modes=compute,private-read,private-write,false-share; shift;;
    --no-diagnostic-trace) diagnostic_trace=0; shift;;
    --dry-run) dry=1; shift;; -h|--help) usage; exit 0;; *) die "unknown argument: $1";;
  esac
done
[[ -z $config ]] || source "$config"
[[ $cas == on || $cas == off || $cas == unchanged ]] || die "--cas must be on, off, or unchanged"
validate_cpu_triplet "$src" "$dst" "$peer"; same_llc_warning "$src" "$dst"
[[ $reps =~ ^[1-9][0-9]*$ && $warmup =~ ^[1-9][0-9]*$ && $measure =~ ^[1-9][0-9]*$ ]] || die "durations and repetitions must be positive"
[[ $target_ops =~ ^[0-9]+$ ]] || die "--target-ops must be non-negative"
[[ $balance_delay_ns =~ ^[0-9]+$ ]] || die "--balance-delay-ns must be non-negative"
[[ $decision_setup_ns =~ ^[0-9]+$ ]] || die "--decision-setup-ns must be non-negative"
[[ $target_nice =~ ^-?([0-9]|1[0-9]|20)$ && $load_nice =~ ^-?([0-9]|1[0-9]|20)$ ]] || die "nice values must be in -20..19"
((-20 <= target_nice && target_nice <= 19 && -20 <= load_nice && load_nice <= 19)) || die "nice values must be in -20..19"
out=$(absolute_path "$out"); binary="$experiments_dir/motivation/cache_opportunity"
if [[ -n $legacy_loads ]]; then
  load_pairs=
  IFS=, read -ra legacy_load_list <<<"$legacy_loads"
  for load in "${legacy_load_list[@]}"; do
    [[ $load =~ ^[0-9]+$ ]] || die "invalid --loads entry: $load"
    load_pairs+="${load_pairs:+,}$load:0"
  done
fi
IFS=, read -ra profile_list <<<"$profiles"; IFS=, read -ra pair_list <<<"$load_pairs"; IFS=, read -ra mode_list <<<"$modes"
IFS=, read -ra placement_list <<<"$placements"
for pair in "${pair_list[@]}"; do
  [[ $pair =~ ^[0-9]+:[0-9]+$ ]] || die "invalid --load-pairs entry '$pair' (expected SRC:DST)"
  if ((balance_trigger)) && [[ ${pair#*:} != 0 ]]; then
    die "--balance-trigger requires destination load 0, got '$pair'"
  fi
done
for p in "${profile_list[@]}"; do awk -v n="$p" '$1 == n {found=1} END {exit !found}' "$TMAS_PROFILE_FILE" || die "unknown profile $p"; done
declare -A placement_enabled=()
for placement in "${placement_list[@]}"; do
  [[ $placement == stay || $placement == move || $placement == linux ]] || die "unknown placement $placement"
  placement_enabled[$placement]=1
done
((${#placement_enabled[@]} > 0)) || die "--placements must not be empty"

if ((dry)); then
  activate_scheduler "$scheduler" "$cas" 1
  echo "+ make -C $experiments_dir/motivation cache_opportunity"
  echo "+ sudo: apply/restore TMAS profiles from $TMAS_PROFILE_FILE"
  echo "+ matrix scheduler=$scheduler cas=$cas profiles=$profiles modes=$modes load_pairs=$load_pairs reps=$reps placements=$placements target_ops=$target_ops target_nice=$target_nice load_nice=$load_nice balance_delay_ns=$balance_delay_ns decision_setup_ns=$decision_setup_ns"
  echo "+ every selected placement is measured without tracing"
  ((diagnostic_trace)) && [[ -n ${placement_enabled[linux]:-} ]] && echo "+ separate traced replay of each policy placement (not used for throughput)"
  exit 0
fi
need make; need python3
((diagnostic_trace == 0)) || [[ -z ${placement_enabled[linux]:-} ]] || need trace-cmd
mkdir -p "$out"; make -C "$experiments_dir/motivation" cache_opportunity
activate_scheduler "$scheduler" "$cas" 0
snapshot="$out/sysctl-before.txt"; tmas_snapshot "$snapshot"
cleanup() { tmas_restore "$snapshot" || true; deactivate_sched_ext 0 || true; }
trap cleanup EXIT INT TERM
trap 'rc=$?; printf "error: micro-matrix failed at line %s (exit %s): %s\n" "$LINENO" "$rc" "$BASH_COMMAND" >&2; exit "$rc"' ERR
printf 'run_id,scheduler,cas,tmas_profile,rep,mode,load,src_load,dst_load,placement,result_csv,diagnostic_result_csv,decision_csv,trace_txt\n' >"$out/manifest.csv"

run_trial() {
  local profile=$1 rep=$2 mode=$3 src_load=$4 dst_load=$5 placement=$6 tag=$7
  local csv="$out/$tag.csv" diagnostic_csv='' trace_txt='' decision_csv='' stderr="$out/$tag.stderr.txt" rc
  local cmd=("$binary" --src "$src" --dst "$dst" --peer "$peer" \
    --src-load "$src_load" --dst-load "$dst_load" --warmup-ms "$warmup" \
    --measure-ms "$measure" --window-us "$window" --hot-bytes "$hot_bytes" \
    --target-ops "$target_ops" --target-nice "$target_nice" --load-nice "$load_nice" \
    --balance-delay-ns "$balance_delay_ns" \
    --decision-setup-ns "$decision_setup_ns" \
    --mode "$mode" --placement "$placement")
  ((balance_trigger == 0)) || cmd+=(--balance-trigger)
  printf 'trial: profile=%s rep=%s mode=%s src_load=%s dst_load=%s placement=%s\n' \
    "$profile" "$rep" "$mode" "$src_load" "$dst_load" "$placement" >&2
  # Every reported placement is timed without tracing. The old harness traced
  # only the policy placement, which biased policy/oracle throughput.
  if "${cmd[@]}" >"$csv" 2>"$stderr"; then
    :
  else
    rc=$?
    echo "error: workload failed for $tag (exit $rc); stderr follows:" >&2
    tail -n 40 "$stderr" >&2 || true
    return "$rc"
  fi
  if [[ $placement == linux && $diagnostic_trace == 1 ]]; then
    trace_txt="$out/$tag.trace.txt"; decision_csv="$out/$tag.decisions.csv"; diagnostic_csv="$out/$tag.diagnostic.csv"
    local event; event=$(tmas_trace_event)
    local trace_args=(-e sched:sched_migrate_task -e sched:sched_switch -e sched:sched_wakeup)
    [[ -z $event ]] || trace_args+=(-e "$event")
    if sudo trace-cmd record -q -o "$out/$tag.dat" "${trace_args[@]}" -- "${cmd[@]}" >"$diagnostic_csv" 2>>"$stderr"; then
      :
    else
      rc=$?
      echo "error: trace/workload failed for $tag (exit $rc); stderr follows:" >&2
      tail -n 40 "$stderr" >&2 || true
      return "$rc"
    fi
    if sudo trace-cmd report -i "$out/$tag.dat" >"$trace_txt" 2>>"$stderr"; then
      :
    else
      rc=$?
      echo "error: trace report failed for $tag (exit $rc); stderr follows:" >&2
      tail -n 40 "$stderr" >&2 || true
      return "$rc"
    fi
    local target_pid
    target_pid=$(awk -F, 'NR==1 {for (i=1;i<=NF;i++) if ($i=="pid") p=i; next} NR==2 && p {print $p; exit}' "$diagnostic_csv")
    [[ $target_pid =~ ^[0-9]+$ ]] || die "could not recover benchmark PID from $diagnostic_csv"
    python3 "$experiments_dir/scheduler-evaluation/parse_trace.py" \
      "$trace_txt" "$decision_csv" cache_opportun "$target_pid"
  fi
  printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
    "$tag" "$scheduler" "$cas" "$profile" "$rep" "$mode" "$src_load" \
    "$src_load" "$dst_load" "$placement" "${csv##*/}" "${diagnostic_csv##*/}" \
    "${decision_csv##*/}" "${trace_txt##*/}" >>"$out/manifest.csv"
}

for profile in "${profile_list[@]}"; do
  assert_tmas_adapter "$profile"; tmas_apply_profile "$profile"
  capture_tmas_metadata "$out/meta-$scheduler-$cas-$profile" "$scheduler" "$cas" "$profile"
  for rep in $(seq 1 "$reps"); do
    for mode in "${mode_list[@]}"; do
      for pair in "${pair_list[@]}"; do
        src_load=${pair%%:*}; dst_load=${pair#*:}
        # Rotate the three placements to remove a systematic thermal/order bias.
        case $(((rep + src_load + dst_load) % 3)) in 0) candidate_order=(stay move linux);; 1) candidate_order=(move linux stay);; *) candidate_order=(linux stay move);; esac
        order=()
        for placement in "${candidate_order[@]}"; do
          [[ -z ${placement_enabled[$placement]:-} ]] || order+=("$placement")
        done
        for placement in "${order[@]}"; do
          run_trial "$profile" "$rep" "$mode" "$src_load" "$dst_load" \
            "$placement" "$scheduler-$cas-$profile-r$rep-$mode-s${src_load}d${dst_load}-$placement"
        done
      done
    done
  done
done
python3 "$here/analyze_micro.py" "$out"
if [[ -n ${placement_enabled[stay]:-} && -n ${placement_enabled[move]:-} && -n ${placement_enabled[linux]:-} ]]; then
  python3 "$here/validate_micro_results.py" "$out" "$TMAS_PROFILE_FILE"
  if python3 -c 'import matplotlib' 2>/dev/null; then python3 "$here/plot_results.py" "$out"; else echo "note: install matplotlib to generate summary plots" >&2; fi
else
  echo "note: partial placement run; wrote placement-trials.csv and skipped joined-result validation" >&2
fi
echo "TMAS microbenchmark results: $out"
