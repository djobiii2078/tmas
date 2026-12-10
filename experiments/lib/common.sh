#!/usr/bin/env bash
set -euo pipefail

die() { echo "error: $*" >&2; exit 2; }
need() { command -v "$1" >/dev/null 2>&1 || die "required command not found: $1"; }

validate_cpu_triplet() {
  local src=$1 dst=$2 peer=$3 online
  [[ $src =~ ^[0-9]+$ && $dst =~ ^[0-9]+$ && $peer =~ ^[0-9]+$ ]] ||
    die "CPU identifiers must be non-negative integers"
  [[ $src != "$dst" && $src != "$peer" && $dst != "$peer" ]] ||
    die "choose three distinct CPUs"
  online=$(< /sys/devices/system/cpu/online)
  for cpu in "$src" "$dst" "$peer"; do
    [[ -d /sys/devices/system/cpu/cpu$cpu ]] || die "CPU $cpu does not exist (online: $online)"
  done
}

same_llc_warning() {
  local a=$1 b=$2 ca cb
  ca=$(readlink -f "/sys/devices/system/cpu/cpu$a/cache/index3" 2>/dev/null || true)
  cb=$(readlink -f "/sys/devices/system/cpu/cpu$b/cache/index3" 2>/dev/null || true)
  if [[ -n $ca && -n $cb ]]; then
    local la lb
    la=$(<"$ca/shared_cpu_list"); lb=$(<"$cb/shared_cpu_list")
    [[ $la == "$lb" ]] || echo "warning: CPUs $a and $b do not appear to share an LLC ($la vs $lb)" >&2
  fi
}

require_same_llc() {
  local a=$1 b=$2 ca cb la lb
  ca=$(readlink -f "/sys/devices/system/cpu/cpu$a/cache/index3" 2>/dev/null || true)
  cb=$(readlink -f "/sys/devices/system/cpu/cpu$b/cache/index3" 2>/dev/null || true)
  [[ -n $ca && -n $cb && -r $ca/shared_cpu_list && -r $cb/shared_cpu_list ]] ||
    die "cannot establish the LLC topology for CPUs $a and $b"
  la=$(<"$ca/shared_cpu_list"); lb=$(<"$cb/shared_cpu_list")
  [[ $la == "$lb" ]] || die "this campaign is scoped to same-LLC migration; CPUs $a and $b have LLC sets $la and $lb"
}

capture_metadata() {
  local out=$1
  mkdir -p "$out"
  {
    echo "timestamp_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "hostname=$(hostname)"
    echo "kernel=$(uname -a)"
    echo "cmdline=$(tr '\n' ' ' </proc/cmdline)"
  } >"$out/run.env"
  lscpu -e=CPU,CORE,SOCKET,NODE,CACHE,ONLINE >"$out/lscpu.txt"
  cp /proc/cpuinfo "$out/cpuinfo.txt"
  [[ -r /proc/sys/kernel/perf_event_paranoid ]] &&
    cp /proc/sys/kernel/perf_event_paranoid "$out/perf_event_paranoid.txt"
  if compgen -G '/proc/sys/kernel/sched_llc_*' >/dev/null; then
    for f in /proc/sys/kernel/sched_llc_*; do
      printf '%s=%s\n' "${f##*/}" "$(<"$f")"
    done >"$out/scam-sysctls.txt"
  fi
}

show_cmd() { printf ' +'; printf ' %q' "$@"; printf '\n'; }

absolute_path() {
  local path=$1 parent base
  if command -v realpath >/dev/null 2>&1; then
    realpath -m -- "$path"
    return
  fi
  parent=$(dirname -- "$path"); base=$(basename -- "$path")
  mkdir -p "$parent"
  printf '%s/%s\n' "$(cd "$parent" && pwd -P)" "$base"
}
