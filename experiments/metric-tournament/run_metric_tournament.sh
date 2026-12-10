#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
src=0; dst=2; peer=4; repetitions=20; warm_times="2000"; pre_ms=5
post_ops=1000000; sizes="16384 65536 262144 1048576 4194304 16777216"
modes="compute private-read private-write stream read-read read-write write-write false-share"
intensities="0 25 50 75 100"; loads="0 1 2 4"; quick=0; dry=0
include_kernel=0; event_file=; output="$here/results/metric-tournament-$(date +%Y%m%d-%H%M%S)"
preflight_only=0
required_events=

usage() { cat <<EOF
usage: sudo $0 --src CPU --dst CPU --peer CPU [options]
  --event-file FILE       TSV: pass, event name, raw perf config
  --required-events LIST  comma-separated names that must be present
  --modes LIST            default: $modes
  --sizes LIST            default: $sizes
  --intensities LIST      default: $intensities
  --loads LIST            default: $loads
  --repetitions N --warm-ms N --warm-times LIST --pre-ms N --post-ops N
  --include-kernel        count kernel activity too (default: user only)
  --output DIR --quick --dry-run --preflight-only

Each pass is a simultaneous perf group. The analyzer never combines events
from different passes. Existing raw JSON files are retained and skipped, so a
partially completed output directory can be resumed with the same arguments.
Before any trials start, every raw event is tested individually and every pass
is tested as a non-multiplexed simultaneous group.
EOF
}

while (($#)); do
  case $1 in
    --src) src=$2; shift 2;; --dst) dst=$2; shift 2;; --peer) peer=$2; shift 2;;
    --event-file) event_file=$2; shift 2;; --modes) modes=$2; shift 2;;
    --required-events) required_events=$2; shift 2;;
    --sizes) sizes=$2; shift 2;; --intensities) intensities=$2; shift 2;;
    --loads) loads=$2; shift 2;; --repetitions) repetitions=$2; shift 2;;
    --warm-ms) warm_times=$2; shift 2;; --warm-times) warm_times=$2; shift 2;;
    --pre-ms) pre_ms=$2; shift 2;;
    --post-ops) post_ops=$2; shift 2;; --include-kernel) include_kernel=1; shift;;
    --output) output=$2; shift 2;; --quick) quick=1; shift;; --dry-run) dry=1; shift;;
    --preflight-only) preflight_only=1; shift;;
    -h|--help) usage; exit 0;; *) echo "unknown argument: $1" >&2; usage; exit 2;;
  esac
done

for value in "$src" "$dst" "$peer" "$repetitions" "$pre_ms" "$post_ops" $warm_times; do
  [[ $value =~ ^[0-9]+$ ]] || { echo "numeric option expected, got '$value'" >&2; exit 2; }
done
[[ $src != "$dst" && $src != "$peer" && $dst != "$peer" ]] || {
  echo "src, dst, and peer must be distinct" >&2; exit 2; }

arch=$(uname -m)
if [[ -z $event_file ]]; then
  case $arch in
    x86_64|amd64)
      cpu_model=$(awk -F: '/^model[[:space:]]*:/{gsub(/ /,"",$2); print $2; exit}' /proc/cpuinfo)
      if [[ $cpu_model == 85 ]]; then
        event_file="$here/events-x86-skylakex.tsv"
      elif [[ $cpu_model == 79 ]]; then
        event_file="$here/events-x86-broadwellx.tsv"
      elif [[ $cpu_model == 63 ]]; then
        event_file="$here/events-x86-haswell.tsv"
      else
        echo "no safe default PMU encoding for x86 model $cpu_model; pass --event-file" >&2
        exit 2
      fi
      ;;
    aarch64|arm64)
      echo "Arm events are core-specific; verify and pass --event-file explicitly" >&2
      exit 2
      ;;
    *) echo "no default event file for architecture $arch" >&2; exit 2;;
  esac
fi
if [[ -z $required_events && $arch == x86_64 ]]; then
  if [[ $(basename "$event_file") == events-x86-skylakex.tsv || \
        $(basename "$event_file") == events-x86-broadwellx.tsv || \
        $(basename "$event_file") == events-x86-haswell.tsv ]]; then
    required_events="read_private_l2_hit,write_private_rfo,coherence_hitm"
  else
    required_events="l1_replacement,l2_demand_hit,xsnp_hitm"
  fi
fi
event_file=$(realpath "$event_file")
[[ -r $event_file ]] || { echo "cannot read event file: $event_file" >&2; exit 2; }
if [[ $arch == x86_64 || $arch == amd64 ]]; then
  actual_cpu_model=$(awk -F: '/^model[[:space:]]*:/{gsub(/ /,"",$2); print $2; exit}' /proc/cpuinfo)
  expected_cpu_models=$(awk -F= '/^# cpu_models=/{gsub(/[[:space:]]/,"",$2); print $2; exit}' "$event_file")
  if [[ -n $expected_cpu_models && ",${expected_cpu_models}," != *",${actual_cpu_model},"* ]]; then
    echo "event file $(basename "$event_file") expects x86 model(s) $expected_cpu_models, found $actual_cpu_model" >&2
    exit 2
  fi
fi

if ((quick)); then
  repetitions=2; warm_times="10 100"; pre_ms=10; post_ops=100000
  sizes="65536 1048576"; modes="compute private-read private-write stream false-share"
  intensities="25 100"; loads="0 2"
fi

[[ " $modes " == *" compute "* ]] || {
  echo "--modes must include compute as the non-cache-sensitive control" >&2
  exit 2
}

output=$(realpath -m "$output")
raw_dir="$output/raw"
mkdir -p "$raw_dir"
# A second collector using the same output directory can otherwise move a
# shared *.tmp file while the first collector is validating it.  Keep the lock
# descriptor open for the lifetime of the script.
command -v flock >/dev/null || {
  echo "flock is required to protect a resumable result directory" >&2
  exit 2
}
exec 9>"$output/.collector.lock"
flock -n 9 || {
  echo "another metric tournament is already writing to $output" >&2
  echo "wait for it to finish or choose a different --output directory" >&2
  exit 2
}
make -C "$here"
python3 -c 'import numpy, scipy, sklearn' || {
  echo "Python requires NumPy, SciPy, and scikit-learn before data collection starts" >&2
  exit 2
}

mapfile -t passes < <(awk -F '\t' '!/^#/ && NF >= 3 {print $1}' "$event_file" | awk '!seen[$0]++')
((${#passes[@]})) || { echo "event file contains no passes" >&2; exit 2; }

event_hash=$(sha256sum "$event_file" | awk '{print $1}')
fingerprint=$(printf '%s\n' "$arch|$src|$dst|$peer|$event_hash|$include_kernel|$modes|$sizes|$intensities|$loads|$repetitions|$warm_times|$pre_ms|$post_ops" | sha256sum | awk '{print $1}')
if [[ -r $output/design.txt ]]; then
  old_fingerprint=$(awk -F= '$1 == "fingerprint" {print $2}' "$output/design.txt")
  [[ $old_fingerprint == "$fingerprint" ]] || {
    echo "refusing to mix a different design into existing output: $output" >&2
    echo "choose a new --output directory or resume with exactly the original options" >&2
    exit 2
  }
fi
{
  echo "timestamp_utc=$(date -u +%FT%TZ)"
  echo "fingerprint=$fingerprint"
  echo "architecture=$arch"
  echo "kernel=$(uname -r)"
  echo "src=$src"
  echo "dst=$dst"
  echo "peer=$peer"
  echo "event_file=$event_file"
  echo "include_kernel=$include_kernel"
  echo "modes=$modes"
  echo "sizes=$sizes"
  echo "intensities=$intensities"
  echo "loads=$loads"
  echo "repetitions=$repetitions"
  echo "warm_times_ms=$warm_times"
  echo "pre_ms=$pre_ms"
  echo "post_ops=$post_ops"
} >"$output/design.txt"
cp "$event_file" "$output/events.tsv"
lscpu >"$output/lscpu.txt"
lscpu -e=CPU,CORE,SOCKET,NODE,CACHE,ONLINE >"$output/lscpu-extended.txt" 2>/dev/null || true
cat /proc/sys/kernel/perf_event_paranoid >"$output/perf_event_paranoid.txt" 2>/dev/null || true

preflight_cmd=(python3 "$here/check_metric_events.py" --probe "$here/migration_metric_probe"
  --event-file "$event_file" --output "$output/event-preflight.csv"
  --src "$src" --dst "$dst" --peer "$peer" --require-events "$required_events")
((include_kernel)) && preflight_cmd+=(--include-kernel)
if ((dry)); then
  printf '+ '; printf '%q ' "${preflight_cmd[@]}"; printf '\n'
else
  "${preflight_cmd[@]}"
fi
((preflight_only)) && exit 0

run_trial() {
  local pass=$1 rep=$2 mode=$3 bytes=$4 intensity=$5 load=$6 warm_ms=$7 placement=$8 raw_events=$9
  local seed_value tag destination temp
  seed_value=$((rep * 1000003 + bytes * 17 + intensity * 101 + load * 1009))
  tag=$(printf '%s-r%03d-%s-b%s-i%03d-l%02d-w%05d-%s' "$pass" "$rep" "$mode" "$bytes" "$intensity" "$load" "$warm_ms" "$placement")
  destination="$raw_dir/$tag.json"
  [[ -s $destination ]] && return
  cmd=("$here/migration_metric_probe" --src "$src" --dst "$dst" --peer "$peer"
       --placement "$placement" --mode "$mode" --bytes "$bytes"
       --warm-ms "$warm_ms" --pre-ms "$pre_ms" --post-ops "$post_ops"
       --load-workers "$load" --intensity "$intensity" --seed "$seed_value"
       --raw-events "$raw_events")
  ((include_kernel)) && cmd+=(--include-kernel)
  if ((dry)); then printf '+ '; printf '%q ' "${cmd[@]}"; printf '\n'; return; fi
  temp="$destination.tmp.$$"
  if ! "${cmd[@]}" >"$temp"; then
    rm -f -- "$temp"
    return 1
  fi
  if ! python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$temp"; then
    rm -f -- "$temp"
    return 1
  fi
  # The directory lock normally makes this test redundant, but retaining an
  # already complete record is safer if a collector from an older harness is
  # still draining when this version starts.
  if [[ -s $destination ]]; then
    rm -f -- "$temp"
  else
    mv -- "$temp" "$destination"
  fi
}

for rep in $(seq 1 "$repetitions"); do
  for mode in $modes; do
    case $mode in
      compute) mode_sizes="65536"; mode_intensities="100";;
      private-read|private-write|stream) mode_sizes=$sizes; mode_intensities="100";;
      *) mode_sizes="65536"; mode_intensities=$intensities;;
    esac
    for bytes in $mode_sizes; do
      for intensity in $mode_intensities; do
        for load in $loads; do
          for warm_ms in $warm_times; do
          # Block event passes within a configuration, reversing their order
          # across blocks so long-term frequency/thermal drift is not a pass effect.
          if (((rep + load + intensity) % 2)); then
            pass_start=0; pass_end=${#passes[@]}; pass_step=1
            order="move stay"
          else
            pass_start=$((${#passes[@]} - 1)); pass_end=-1; pass_step=-1
            order="stay move"
          fi
          for ((pass_index=pass_start; pass_index != pass_end; pass_index+=pass_step)); do
            pass=${passes[$pass_index]}
            raw_events=$(awk -F '\t' -v p="$pass" '!/^#/ && $1 == p {printf "%s%s:%s", sep, $2, $3; sep=","}' "$event_file")
            [[ -n $raw_events ]] || continue
            for placement in $order; do
              run_trial "$pass" "$rep" "$mode" "$bytes" "$intensity" "$load" "$warm_ms" "$placement" "$raw_events"
            done
          done
          done
        done
      done
    done
  done
done

((dry)) && exit 0
find "$raw_dir" -maxdepth 1 -type f -name '*.json' -print0 | sort -z | xargs -0 cat >"$output/trials.jsonl"
python3 "$here/analyze_metric_tournament.py" "$output"
python3 "$here/plot_metric_tournament.py" "$output" || echo "warning: plotting failed; CSV analysis is preserved" >&2
echo "metric tournament results: $output"
