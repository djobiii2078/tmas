#!/usr/bin/env bash
# Shared helpers for the TMAS evaluation matrix. Source after enabling set -euo.

tmas_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
experiments_dir=$(cd "$tmas_dir/.." && pwd)
source "$experiments_dir/lib/common.sh"

TMAS_SYSCTL_DIR=${TMAS_SYSCTL_DIR:-/proc/sys/kernel}
TMAS_PROFILE_FILE=${TMAS_PROFILE_FILE:-$tmas_dir/profiles.tsv}

tmas_trace_event() {
  local root event
  # Depending on the distribution and mount setup, the same tracing instance
  # is exposed through tracefs or through debugfs.  trace-cmd accepts the
  # subsystem:event name in either case, so discovery must not require one
  # particular mount point.
  for root in /sys/kernel/tracing /sys/kernel/debug/tracing; do
    for event in sched_tmas_decision sched_scam_decision; do
      if [[ -d $root/events/sched/$event ]]; then
        printf 'sched:%s\n' "$event"
        return 0
      fi
    done
  done
}

tmas_sysctl_path() { printf '%s/%s\n' "$TMAS_SYSCTL_DIR" "$1"; }

tmas_abi() {
  if [[ -e $(tmas_sysctl_path sched_tmas_enabled) ]]; then
    printf 'supported\n'
  elif [[ -e $(tmas_sysctl_path sched_llc_vs_sched) ]]; then
    printf 'legacy\n'
  else
    printf 'none\n'
  fi
}

tmas_snapshot() {
  local out=$1 key path
  : >"$out"
  for key in sched_tmas_enabled sched_tmas_enforce \
    sched_tmas_private_weight_permille sched_tmas_coherence_weight_permille \
    sched_tmas_fixed_cost_ns sched_tmas_margin_ns sched_tmas_same_llc_zero \
    sched_tmas_policy sched_tmas_benefit_per_task_ns \
    sched_tmas_pmu_ready_cpus sched_tmas_l1_lines_max sched_tmas_l2_lines_max \
    sched_tmas_l1_refill_cost_ns sched_tmas_l2_refill_cost_ns \
    sched_tmas_cost_ewma_shift \
    sched_tmas_dm_streak sched_tmas_dm_reuse \
    sched_llc_vs_sched sched_llc_vs_sched_enable sched_llc_dm_streak \
    sched_llc_dm_reuse sched_llc_dm_cache_allow sched_llc_use_cache_cost \
    sched_llc_use_mig_cost sched_llc_wakeup_hook sched_llc_lb_hook \
    sched_llc_same_llc_only; do
    path=$(tmas_sysctl_path "$key")
    # A stock kernel has none of these controls.  Keep the snapshot empty and
    # successful instead of returning the status of the final negative probe.
    if [[ -r $path ]]; then
      printf '%s=%s\n' "$key" "$(<"$path")" >>"$out"
    fi
  done
}

tmas_write() {
  local key=$1 value=$2 path
  path=$(tmas_sysctl_path "$key")
  [[ -e $path ]] || die "TMAS control is absent: $path"
  printf '%s' "$value" | sudo tee "$path" >/dev/null
}

tmas_restore() {
  local snapshot=$1 key value
  [[ -r $snapshot ]] || return 0
  while IFS='=' read -r key value; do
    [[ $key == sched_tmas_pmu_ready_cpus ]] && continue
    [[ -n $key ]] && tmas_write "$key" "$value"
  done <"$snapshot"
}

tmas_apply_profile() {
  local name=$1 row
  row=$(awk -v n="$name" '$1 == n {print; exit}' "$TMAS_PROFILE_FILE")
  [[ -n $row ]] || die "unknown TMAS profile '$name' (see $TMAS_PROFILE_FILE)"
  local profile tracking enforcement streak reuse cache_allow cache fixed wake lb scope
  read -r profile tracking enforcement streak reuse cache_allow cache fixed wake lb scope <<<"$row"
  local abi; abi=$(tmas_abi)
  if [[ $abi == none ]]; then
    [[ $name == off ]] || die "profile '$name' requires a TMAS/SCAM kernel ABI"
    return 0
  fi
  if [[ $abi == supported ]]; then
    tmas_write sched_tmas_enabled "$tracking"
    tmas_write sched_tmas_enforce "$enforcement"
    tmas_write sched_tmas_dm_streak "$streak"
    tmas_write sched_tmas_dm_reuse "$reuse"
    local private_weight coherence_weight
    private_weight=$((cache ? ${TMAS_PRIVATE_WEIGHT_PERMILLE:-1000} : 0))
    coherence_weight=$((cache ? ${TMAS_COHERENCE_WEIGHT_PERMILLE:-0} : 0))
    [[ $name == *no-private* ]] && private_weight=0
    [[ $name == *no-coherence* ]] && coherence_weight=0
    tmas_write sched_tmas_private_weight_permille "$private_weight"
    tmas_write sched_tmas_coherence_weight_permille "$coherence_weight"
    tmas_write sched_tmas_fixed_cost_ns "$((fixed ? ${TMAS_FIXED_COST_NS:-5000} : 0))"
    tmas_write sched_tmas_margin_ns "${TMAS_MARGIN_NS:-0}"
    tmas_write sched_tmas_benefit_per_task_ns "${TMAS_BENEFIT_PER_TASK_NS:-0}"
    tmas_write sched_tmas_same_llc_zero "${TMAS_SAME_LLC_ZERO:-1}"
    tmas_write sched_tmas_policy "${TMAS_POLICY:-0}"
  else
    [[ $name != *no-private* && $name != *no-coherence* ]] || \
      die "profile '$name' requires the supported TMAS ABI with separate private/coherence weights"
    tmas_write sched_llc_vs_sched "$tracking"
    tmas_write sched_llc_vs_sched_enable "$enforcement"
    tmas_write sched_llc_dm_streak "$streak"
    tmas_write sched_llc_dm_reuse "$reuse"
    tmas_write sched_llc_dm_cache_allow "$cache_allow"
    tmas_write sched_llc_use_cache_cost "$cache"
    tmas_write sched_llc_use_mig_cost "$fixed"
    tmas_write sched_llc_wakeup_hook "$wake"
    tmas_write sched_llc_lb_hook "$lb"
    tmas_write sched_llc_same_llc_only "$scope"
  fi
}

run_hook() {
  local label=$1 command=${2:-}
  [[ -n $command ]] || die "no activation command configured for $label"
  echo "+ [$label] $command" >&2
  bash -lc "$command"
}

activate_scheduler() {
  local scheduler=$1 cas=$2 dry=${3:-0} var command cas_var cas_command
  case $scheduler in
    cfs) var=CFS_ACTIVATE_CMD;;
    eevdf) var=EEVDF_ACTIVATE_CMD;;
    scx_lavd) var=SCX_LAVD_ACTIVATE_CMD;;
    scx_pandemonium) var=SCX_PANDEMONIUM_ACTIVATE_CMD;;
    *) die "unknown scheduler '$scheduler'";;
  esac
  command=${!var:-}
  if [[ -z $command && ($scheduler == cfs || $scheduler == eevdf) ]]; then
    echo "note: labeling the already-booted kernel as $scheduler; set $var to validate or switch kernels" >&2
  elif ((dry)); then
    echo "+ [$scheduler] $command"
  else
    run_hook "$scheduler" "$command"
  fi
  if [[ $cas != unchanged ]]; then
    cas_var="${scheduler^^}_CAS_${cas^^}_CMD"
    cas_command=${!cas_var:-}
    if [[ -z $cas_command ]]; then
      echo "note: CAS=$cas is a recorded label only; set $cas_var when CAS is runtime-switchable" >&2
    elif ((dry)); then
      echo "+ [CAS $cas] $cas_command"
    else
      run_hook "CAS $cas" "$cas_command"
    fi
  fi
}

deactivate_sched_ext() {
  local dry=${1:-0}
  [[ -n ${SCX_STOP_CMD:-} ]] || return 0
  if ((dry)); then echo "+ [stop sched_ext] $SCX_STOP_CMD"; else run_hook "stop sched_ext" "$SCX_STOP_CMD"; fi
}

assert_tmas_adapter() {
  local profile=$1 require_decision_trace=${2:-1} row cache ready
  [[ $profile == off ]] && return 0
  [[ $(tmas_abi) != none ]] || die "profile '$profile' requires a TMAS/SCAM kernel ABI"
  if [[ $(tmas_abi) == supported ]]; then
    if ((require_decision_trace)); then
      [[ $(tmas_trace_event) == sched:sched_tmas_decision ]] || \
        die "supported TMAS ABI is present but sched:sched_tmas_decision is absent; boot the corrected kernel or disable diagnostic tracing"
    fi
    row=$(awk -v n="$profile" '$1 == n {print; exit}' "$TMAS_PROFILE_FILE")
    read -r _ _ _ _ _ _ cache _ _ _ _ <<<"$row"
    if ((cache)); then
      [[ -r $(tmas_sysctl_path sched_tmas_pmu_ready_cpus) ]] || \
        die "profile '$profile' needs the TMAS PMU backend, but sched_tmas_pmu_ready_cpus is absent"
      ready=$(<"$(tmas_sysctl_path sched_tmas_pmu_ready_cpus)")
      ((ready > 0)) || die "TMAS PMU backend has no ready CPUs; inspect dmesg for PMU reservation/model errors"
    fi
  else
    if ((require_decision_trace)); then
      [[ -n $(tmas_trace_event) ]] || die "legacy SCAM decision tracepoint is absent"
    fi
  fi
}

capture_tmas_metadata() {
  local out=$1 scheduler=$2 cas=$3 profile=$4
  capture_metadata "$out"
  {
    printf 'scheduler=%s\ncas=%s\ntmas_profile=%s\n' "$scheduler" "$cas" "$profile"
    printf 'git_commit=%s\n' "$(git -C "$experiments_dir/.." rev-parse HEAD 2>/dev/null || echo unknown)"
    # These files are optional on a normal CFS/EEVDF boot.  Do not let a
    # negative probe become the status of this command group: callers use
    # `set -e`, so the old `[[ ... ]] && printf ...` form silently aborted the
    # experiment whenever sched_ext was inactive.
    if [[ -r /sys/kernel/sched_ext/state ]]; then
      printf 'sched_ext_state=%s\n' "$(</sys/kernel/sched_ext/state)"
    fi
    if [[ -r /sys/kernel/sched_ext/root/ops ]]; then
      printf 'sched_ext_ops=%s\n' "$(</sys/kernel/sched_ext/root/ops)"
    fi
  } >>"$out/run.env"
  tmas_snapshot "$out/tmas-sysctls.txt"
}
