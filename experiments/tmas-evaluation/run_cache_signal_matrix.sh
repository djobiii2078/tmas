#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); source "$here/lib.sh"
arch=$(uname -m); pairs=; event=; seconds=5; reps=10; intensities=10,25,50,75,100
out="$here/results/cache-signal-$(date +%Y%m%d-%H%M%S)"; dry=0
usage() { cat <<EOF
usage: $0 --pairs NAME:CPU0:CPU1[,NAME:CPU0:CPU1...] [options]
  --arch x86_64|aarch64        selects only a documented default event
  --event PERF_EVENT           override TMAS candidate (recommended)
  --seconds N --repetitions N --intensities LIST --output DIR
  --quick --dry-run

Use topology names such as smt, same-llc, cross-llc, and cross-numa. The runner
crosses every pair with private/read-read controls, coherence patterns,
streaming misses, and intensity. TMAS is disabled while perf owns its counter.
EOF
}
while (($#)); do case $1 in
  --pairs) pairs=$2; shift 2;; --arch) arch=$2; shift 2;; --event) event=$2; shift 2;;
  --seconds) seconds=$2; shift 2;; --repetitions) reps=$2; shift 2;; --intensities) intensities=$2; shift 2;;
  --output) out=$2; shift 2;; --quick) seconds=2; reps=2; intensities=25,100; shift;;
  --dry-run) dry=1; shift;; -h|--help) usage; exit 0;; *) die "unknown argument: $1";; esac; done
[[ -n $pairs ]] || die "--pairs is required"
case $arch in x86_64|amd64) default_event=r04d2;; aarch64|arm64) default_event=r48;; *) default_event=;; esac
event=${event:-$default_event}; [[ -n $event ]] || die "no default for $arch; pass --event after consulting the PMU manual"
out=$(absolute_path "$out"); IFS=, read -ra pair_list <<<"$pairs"
if ((dry)); then echo "+ event=$event arch=$arch output=$out"; fi
for spec in "${pair_list[@]}"; do
  IFS=: read -r name cpu0 cpu1 extra <<<"$spec"
  [[ -n $name && $cpu0 =~ ^[0-9]+$ && $cpu1 =~ ^[0-9]+$ && -z ${extra:-} ]] || die "bad pair '$spec'; expected NAME:CPU0:CPU1"
  cmd=("$experiments_dir/run_cache_pressure_validation.sh" --cpu0 "$cpu0" --cpu1 "$cpu1" --events "cycles,instructions,cache-references,cache-misses,$event" --seconds "$seconds" --repetitions "$reps" --intensities "${intensities//,/ }" --output "$out/$name")
  ((dry)) && cmd+=(--dry-run)
  "${cmd[@]}"
done
((dry)) && exit 0
printf 'architecture=%s\ncandidate_event=%s\npairs=%s\n' "$arch" "$event" "$pairs" >"$out/design.txt"
python3 "$here/analyze_cache_signal.py" "$out" "$event"
if python3 -c 'import matplotlib' 2>/dev/null; then python3 "$here/plot_results.py" "$out"; else echo "note: install matplotlib to generate summary plots" >&2; fi
echo "TMAS cache-signal results: $out"
