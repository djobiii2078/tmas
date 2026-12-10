#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/../tmas-evaluation/lib.sh"
config=; scheduler=eevdf; cas=on; src=0; dst=2; peer=4
profiles=off,observe,full; modes=compute,private-read; pairs=0:0,1:0,2:1,4:2,8:7
reps=30; warmup=2000; measure=3000; hot=262144
out="$here/results/overhead-$(date +%Y%m%d-%H%M%S)"; dry=0
usage() { echo "usage: sudo $0 --config FILE [--src N --dst N --peer N --profiles LIST --modes LIST --load-pairs LIST --repetitions N --output DIR --dry-run]"; }
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --scheduler) scheduler=$2; shift 2;; --cas) cas=$2; shift 2;;
  --src) src=$2; shift 2;; --dst) dst=$2; shift 2;; --peer) peer=$2; shift 2;;
  --profiles) profiles=$2; shift 2;; --modes) modes=$2; shift 2;; --load-pairs) pairs=$2; shift 2;;
  --repetitions) reps=$2; shift 2;; --warmup-ms) warmup=$2; shift 2;; --measure-ms) measure=$2; shift 2;;
  --hot-bytes) hot=$2; shift 2;; --output) out=$2; shift 2;; --dry-run) dry=1; shift;;
  -h|--help) usage; exit 0;; *) usage; exit 2;; esac; done
[[ -r $config ]] || die "--config FILE is required"
source "$config"
validate_cpu_triplet "$src" "$dst" "$peer"; require_same_llc "$src" "$dst"
out=$(absolute_path "$out"); binary="$experiments_dir/motivation/cache_opportunity"
IFS=, read -ra profile_list <<<"$profiles"; IFS=, read -ra mode_list <<<"$modes"; IFS=, read -ra pair_list <<<"$pairs"
if ((dry)); then
  activate_scheduler "$scheduler" "$cas" 1
  echo "+ make -C $experiments_dir/motivation cache_opportunity"
  echo "+ tracing disabled; profiles=$profiles modes=$modes pairs=$pairs reps=$reps"
  exit 0
fi
need perf; mkdir -p "$out"; make -C "$experiments_dir/motivation" cache_opportunity
activate_scheduler "$scheduler" "$cas" 0
snapshot="$out/sysctl-before.txt"; tmas_snapshot "$snapshot"
trap 'tmas_restore "$snapshot" || true; deactivate_sched_ext 0 || true' EXIT INT TERM
rapl_path=${RAPL_ENERGY_UJ_PATH:-/sys/class/powercap/intel-rapl:0/energy_uj}
rapl_max_path=${RAPL_MAX_ENERGY_UJ_PATH:-/sys/class/powercap/intel-rapl:0/max_energy_range_uj}
read_rapl() { [[ -r $rapl_path ]] && printf '%s' "$(<"$rapl_path")" || true; }
echo 'run_id,profile,rep,mode,load_pair,src_load,dst_load,total_ops,elapsed_ns,ops_per_sec,cpu_migrations,energy_uj,energy_uj_per_million_ops,perf_file,result_file' >"$out/overhead-trials.csv"
for profile in "${profile_list[@]}"; do
  assert_tmas_adapter "$profile"; tmas_apply_profile "$profile"
  capture_tmas_metadata "$out/meta-$profile" "$scheduler" "$cas" "$profile"
done

# Interleave profiles within every cell. Rotate the first profile by
# repetition so thermal drift and a fixed first-run effect are not assigned to
# the same policy throughout the campaign.
for rep in $(seq 1 "$reps"); do for mode in "${mode_list[@]}"; do for pair in "${pair_list[@]}"; do
  for profile_step in $(seq 0 $((${#profile_list[@]} - 1))); do
    profile_index=$(((rep - 1 + profile_step) % ${#profile_list[@]}))
    profile=${profile_list[$profile_index]}
    tmas_apply_profile "$profile"
    src_load=${pair%%:*}; dst_load=${pair#*:}; tag="$profile-r$rep-$mode-s${src_load}d${dst_load}"
    csv="$out/$tag.csv"; perf_out="$out/$tag.perf.txt"
    cmd=("$binary" --src "$src" --dst "$dst" --peer "$peer" --src-load "$src_load" --dst-load "$dst_load" --warmup-ms "$warmup" --measure-ms "$measure" --window-us "$measure" --hot-bytes "$hot" --mode "$mode" --placement linux)
    # Software events avoid consuming the hardware PMU counters reserved by TMAS. No tracepoint is enabled.
    energy_before=$(read_rapl)
    perf stat -x ';' -e task-clock,context-switches,cpu-migrations,page-faults -o "$perf_out" -- "${cmd[@]}" >"$csv"
    energy_after=$(read_rapl); energy=; energy_per_million=
    # Resolve fields by name.  The benchmark schema has changed over time;
    # positional extraction previously mistook src_residency_ns for total_ops
    # and initial_cpu for migrations.
    read -r ops elapsed migrations < <(awk -F, '
      NR == 1 {
        for (i = 1; i <= NF; i++) field[$i] = i
        if (!("total_ops" in field) || !("elapsed_ns" in field) || !("migrations" in field))
          exit 2
        next
      }
      { o = $(field["total_ops"]); e = $(field["elapsed_ns"]); m = $(field["migrations"]) }
      END { if (NR > 1) print o, e, m }
    ' "$csv")
    [[ $ops =~ ^[0-9]+$ && $elapsed =~ ^[0-9]+$ && $migrations =~ ^-?[0-9]+$ ]] || \
      die "could not extract total_ops, elapsed_ns, and migrations from $csv"
    rate=$(awk -v o="$ops" -v e="$elapsed" 'BEGIN{printf "%.9f",o*1e9/e}')
    if [[ $energy_before =~ ^[0-9]+$ && $energy_after =~ ^[0-9]+$ ]]; then
      if ((energy_after >= energy_before)); then energy=$((energy_after-energy_before));
      elif [[ -r $rapl_max_path ]]; then energy=$(( $(<"$rapl_max_path") - energy_before + energy_after )); fi
      [[ -z $energy ]] || energy_per_million=$(awk -v e="$energy" -v o="$ops" 'BEGIN{printf "%.9f",e*1e6/o}')
    fi
    echo "$tag,$profile,$rep,$mode,$pair,$src_load,$dst_load,$ops,$elapsed,$rate,$migrations,$energy,$energy_per_million,${perf_out##*/},${csv##*/}" >>"$out/overhead-trials.csv"
  done
done; done; done
python3 "$here/analyze_overhead.py" "$out"
echo "TMAS overhead results: $out"
