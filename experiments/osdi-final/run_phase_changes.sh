#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/../tmas-evaluation/lib.sh"
config=; scheduler=eevdf; cas=on; src=0; dst=2; peer=4
profiles=off,no-memory,memory-1,memory-3,memory-5,memory-10
sequences=private-read:compute,private-read:false-share; pairs=2:0,4:2
reps=20; phases=20; phase_ms=250; window_ms=25; warmup=1000; hot=262144
out="$here/results/phase-$(date +%Y%m%d-%H%M%S)"; dry=0; diagnostic_trace=1
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --scheduler) scheduler=$2; shift 2;; --cas) cas=$2; shift 2;;
  --src) src=$2; shift 2;; --dst) dst=$2; shift 2;; --peer) peer=$2; shift 2;;
  --profiles) profiles=$2; shift 2;; --sequences) sequences=$2; shift 2;; --load-pairs) pairs=$2; shift 2;;
  --repetitions) reps=$2; shift 2;; --phases) phases=$2; shift 2;; --phase-ms) phase_ms=$2; shift 2;;
  --window-ms) window_ms=$2; shift 2;;
  --warmup-ms) warmup=$2; shift 2;; --hot-bytes) hot=$2; shift 2;; --output) out=$2; shift 2;;
  --dry-run) dry=1; shift;; -h|--help) echo "usage: sudo $0 --config FILE [options]"; exit 0;;
  --no-diagnostic-trace) diagnostic_trace=0; shift;;
  *) die "unknown argument $1";; esac; done
[[ -r $config ]] || die "--config FILE is required"
source "$config"; validate_cpu_triplet "$src" "$dst" "$peer"; require_same_llc "$src" "$dst"
out=$(absolute_path "$out"); binary="$experiments_dir/motivation/phase_change"
IFS=, read -ra profile_list <<<"$profiles"; IFS=, read -ra sequence_list <<<"$sequences"; IFS=, read -ra pair_list <<<"$pairs"
if ((dry)); then
  activate_scheduler "$scheduler" "$cas" 1
  echo "+ make -C $experiments_dir/motivation phase_change"
  echo "+ profiles=$profiles sequences=$sequences pairs=$pairs phases=$phases"
  exit 0
fi
mkdir -p "$out"; make -C "$experiments_dir/motivation" phase_change
((diagnostic_trace == 0)) || need trace-cmd
activate_scheduler "$scheduler" "$cas" 0
snapshot="$out/sysctl-before.txt"; tmas_snapshot "$snapshot"
trap 'tmas_restore "$snapshot" || true; deactivate_sched_ext 0 || true' EXIT INT TERM
echo 'run_id,profile,rep,sequence,load_pair,src_load,dst_load,result_file' >"$out/phase-manifest.csv"
for profile in "${profile_list[@]}"; do
  assert_tmas_adapter "$profile"; tmas_apply_profile "$profile"
  capture_tmas_metadata "$out/meta-$profile" "$scheduler" "$cas" "$profile"
  for rep in $(seq 1 "$reps"); do for sequence in "${sequence_list[@]}"; do
    first=${sequence%%:*}; second=${sequence#*:}
    for pair in "${pair_list[@]}"; do
      src_load=${pair%%:*}; dst_load=${pair#*:}
      tag="$profile-r$rep-${first}-${second}-s${src_load}d${dst_load}"
      "$binary" --src "$src" --dst "$dst" --peer "$peer" --src-load "$src_load" --dst-load "$dst_load" --first "$first" --second "$second" --phases "$phases" --phase-ms "$phase_ms" --window-ms "$window_ms" --warmup-ms "$warmup" --hot-bytes "$hot" >"$out/$tag.csv"
      echo "$tag,$profile,$rep,$sequence,$pair,$src_load,$dst_load,$tag.csv" >>"$out/phase-manifest.csv"
    done
  done; done
  if ((diagnostic_trace)); then
    sequence=${sequence_list[0]}; first=${sequence%%:*}; second=${sequence#*:}
    pair=${pair_list[0]}; src_load=${pair%%:*}; dst_load=${pair#*:}; tag="diagnostic-$profile"
    trace_args=(-e sched:sched_migrate_task); event=$(tmas_trace_event); [[ -z $event ]] || trace_args+=(-e "$event")
    # The documented invocation runs this whole script as root; redirects are therefore writable.
    # shellcheck disable=SC2024
    sudo trace-cmd record -q -o "$out/$tag.dat" "${trace_args[@]}" -- "$binary" --src "$src" --dst "$dst" --peer "$peer" --src-load "$src_load" --dst-load "$dst_load" --first "$first" --second "$second" --phases 4 --phase-ms "$phase_ms" --window-ms "$window_ms" --warmup-ms "$warmup" --hot-bytes "$hot" >"$out/$tag.csv"
    # shellcheck disable=SC2024
    sudo trace-cmd report -i "$out/$tag.dat" >"$out/$tag.trace.txt"
    target_pid=$(awk -F, 'NR==2{print $12;exit}' "$out/$tag.csv")
    python3 "$experiments_dir/scheduler-evaluation/parse_trace.py" "$out/$tag.trace.txt" "$out/$tag.decisions.csv" phase_change "$target_pid"
  fi
done
python3 "$here/analyze_phase_changes.py" "$out"
echo "phase-change results: $out"
