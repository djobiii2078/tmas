#!/usr/bin/env bash
set -euo pipefail
if [[ $# -lt 3 ]]; then echo "usage: $0 OUTPUT_DIR TASK_COMM -- command..." >&2; exit 2; fi
out=$1; comm=$2; shift 2; [[ ${1:-} == -- ]] && shift; mkdir -p "$out"
reps=${REPETITIONS:-10}; base=/proc/sys/kernel
[[ -e "$base/sched_llc_vs_sched" ]] || { echo "boot the SCAM kernel first" >&2; exit 2; }
old_enable=$(<"$base/sched_llc_vs_sched"); old_policy=$(<"$base/sched_llc_vs_sched_enable")
old_streak=$(<"$base/sched_llc_dm_streak"); old_reuse=$(<"$base/sched_llc_dm_reuse")
old_cache_allow=$(<"$base/sched_llc_dm_cache_allow")
old_cache=$(<"$base/sched_llc_use_cache_cost"); old_mig=$(<"$base/sched_llc_use_mig_cost")
old_wake=$(<"$base/sched_llc_wakeup_hook"); old_lb=$(<"$base/sched_llc_lb_hook")
old_scope=$(<"$base/sched_llc_same_llc_only")
trap 'for kv in sched_llc_vs_sched:$old_enable sched_llc_vs_sched_enable:$old_policy sched_llc_dm_streak:$old_streak sched_llc_dm_reuse:$old_reuse sched_llc_dm_cache_allow:$old_cache_allow sched_llc_use_cache_cost:$old_cache sched_llc_use_mig_cost:$old_mig sched_llc_wakeup_hook:$old_wake sched_llc_lb_hook:$old_lb sched_llc_same_llc_only:$old_scope; do printf "%s" "${kv#*:}" | sudo tee "$base/${kv%%:*}" >/dev/null; done' EXIT

# The evaluated x86 event and calibration apply within one LLC by default.
printf 1 | sudo tee "$base/sched_llc_same_llc_only" >/dev/null

# name, tracking, policy, streak, reuse, cache-allow, cache-cost, migration-cost, wakeup, load-balance
configs=(
  "linux,0,0,5,0,1,1,1,1,1" "observe,1,0,5,0,1,1,1,1,1"
  "scam-no-memory,1,1,5,0,1,1,1,1,1" "scam-block-memory,1,1,5,5,0,1,1,1,1"
  "scam-no-cache,1,1,5,0,1,0,1,1,1" "scam-no-mig-cost,1,1,5,0,1,1,0,1,1"
  "scam-wakeup-only,1,1,5,0,1,1,1,1,0" "scam-lb-only,1,1,5,0,1,1,1,0,1"
  "scam-1x1,1,1,1,1,1,1,1,1,1" "scam-3x3,1,1,3,3,1,1,1,1,1"
  "scam-5x5,1,1,5,5,1,1,1,1,1" "scam-10x10,1,1,10,10,1,1,1,1,1")
for cfg in "${configs[@]}"; do
  IFS=, read -r name tracking policy streak reuse cache_allow cache mig wake lb <<<"$cfg"
  printf '%s' "$tracking" | sudo tee "$base/sched_llc_vs_sched" >/dev/null
  printf '%s' "$policy" | sudo tee "$base/sched_llc_vs_sched_enable" >/dev/null
  printf '%s' "$streak" | sudo tee "$base/sched_llc_dm_streak" >/dev/null
  printf '%s' "$reuse" | sudo tee "$base/sched_llc_dm_reuse" >/dev/null
  printf '%s' "$cache_allow" | sudo tee "$base/sched_llc_dm_cache_allow" >/dev/null
  printf '%s' "$cache" | sudo tee "$base/sched_llc_use_cache_cost" >/dev/null
  printf '%s' "$mig" | sudo tee "$base/sched_llc_use_mig_cost" >/dev/null
  printf '%s' "$wake" | sudo tee "$base/sched_llc_wakeup_hook" >/dev/null
  printf '%s' "$lb" | sudo tee "$base/sched_llc_lb_hook" >/dev/null
  for rep in $(seq 1 "$reps"); do
    "$(dirname "$0")/run_with_trace.sh" "$out/$name-r$rep" "$comm" -- "$@"
  done
done
python3 "$(dirname "$0")/summarize_decisions.py" "$out"
python3 "$(dirname "$0")/plot_scheduler_results.py" "$out"
