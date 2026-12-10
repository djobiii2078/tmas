#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
source "$here/../tmas-evaluation/lib.sh"
config=; schedulers=eevdf,scx_lavd,scx_pandemonium; profiles=off,pin,full
background=0,28,50,71,100; repetitions=10; seconds=10
output="$here/results/gapbs-$(date +%Y%m%d-%H%M%S)"; dry=0; trace_reps=1; cas=on

usage() { cat <<EOF
usage: sudo $0 --config FILE [options]
  --schedulers LIST --profiles off,pin,full,... --background-loads LIST
  --seconds N (1..10) --repetitions N --output DIR --dry-run
  --cas on|off|unchanged --diagnostic-trace-repetitions N

The config must define GAPBS_BFS_CMD and GAPBS_PR_CMD. Each command must finish
normally within --seconds; a timeout aborts the campaign rather than reporting
a truncated graph traversal. GAPBS_BFS_COMM and GAPBS_PR_COMM default to bfs
and pr and are used to filter scheduler traces.
EOF
}
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --schedulers) schedulers=$2; shift 2;;
  --profiles) profiles=$2; shift 2;; --background-loads) background=$2; shift 2;;
  --seconds) seconds=$2; shift 2;; --repetitions) repetitions=$2; shift 2;;
  --cas) cas=$2; shift 2;; --diagnostic-trace-repetitions) trace_reps=$2; shift 2;;
  --output) output=$2; shift 2;; --dry-run) dry=1; shift;;
  -h|--help) usage; exit 0;; *) echo "unknown argument: $1" >&2; exit 2;; esac; done
[[ -n $config && -r $config ]] || die "--config FILE is required"
source "$config"
: "${GAPBS_BFS_CMD:?set GAPBS_BFS_CMD in the config}"
: "${GAPBS_PR_CMD:?set GAPBS_PR_CMD in the config}"
[[ $seconds =~ ^[1-9]$|^10$ ]] || die "--seconds must be between 1 and 10"
[[ $repetitions =~ ^[1-9][0-9]*$ ]] || die "--repetitions must be positive"
[[ $trace_reps =~ ^[0-9]+$ ]] || die "--diagnostic-trace-repetitions must be non-negative"
output=$(absolute_path "$output")
IFS=, read -ra scheduler_list <<<"$schedulers"
IFS=, read -ra profile_list <<<"$profiles"
IFS=, read -ra background_list <<<"$background"

validate_gapbs_command() {
  local label=$1 command=$2 executable token expect_graph=0 graph=
  # GAPBS commands are site configuration, not generated shell fragments. The
  # first whitespace-delimited token must therefore name the executable.
  executable=${command%%[[:space:]]*}
  executable=${executable#\"}; executable=${executable%\"}
  executable=${executable#\'}; executable=${executable%\'}
  if [[ $executable == */* ]]; then
    [[ -e $executable ]] || die "$label executable does not exist: $executable"
    [[ -x $executable ]] || die "$label executable is not executable: $executable"
  else
    command -v "$executable" >/dev/null 2>&1 || die "$label executable is not in PATH: $executable"
  fi
  # Catch the common placeholder / missing graph before starting a matrix.
  for token in $command; do
    if ((expect_graph)); then graph=$token; expect_graph=0; continue; fi
    [[ $token != -f ]] || expect_graph=1
  done
  ((expect_graph == 0)) || die "$label command has -f without a graph path"
  if [[ -n $graph ]]; then
    graph=${graph#\"}; graph=${graph%\"}; graph=${graph#\'}; graph=${graph%\'}
    [[ -r $graph ]] || die "$label graph is not readable: $graph"
  fi
}

validate_gapbs_command BFS "$GAPBS_BFS_CMD"
validate_gapbs_command PageRank "$GAPBS_PR_CMD"

if ((dry)); then
  echo "+ GAPBS schedulers=$schedulers profiles=$profiles loads=$background reps=$repetitions timeout=${seconds}s"
  printf '+ BFS: %s\n+ PR: %s\n' "$GAPBS_BFS_CMD" "$GAPBS_PR_CMD"
  exit 0
fi
((trace_reps == 0)) || need trace-cmd; need timeout; need python3
mkdir -p "$output"
{
  printf 'gapbs_bfs_cmd=%s\n' "$GAPBS_BFS_CMD"
  printf 'gapbs_pr_cmd=%s\n' "$GAPBS_PR_CMD"
  printf 'gapbs_bfs_comm=%s\n' "${GAPBS_BFS_COMM:-bfs}"
  printf 'gapbs_pr_comm=%s\n' "${GAPBS_PR_COMM:-pr}"
  printf 'gapbs_pin_cpus=%s\n' "${GAPBS_PIN_CPUS:-}"
} >"$output/workload-config.txt"
snapshot="$output/sysctl-before.txt"; tmas_snapshot "$snapshot"
load_pid=
cleanup_trial() {
  [[ -z ${load_pid:-} ]] || { kill "$load_pid" 2>/dev/null || true; wait "$load_pid" 2>/dev/null || true; }
  load_pid=
}
cleanup_all() { cleanup_trial; tmas_restore "$snapshot" || true; deactivate_sched_ext 0 || true; }
trap cleanup_all EXIT INT TERM
printf 'run_id,scheduler,cas,tmas_profile,kernel,rep,background_load_pct,background_workers,stdout_file,stderr_file,diagnostic_stdout_file,decision_csv,trace_txt,wall_seconds,placement_file\n' >"$output/gapbs-manifest.csv"

gapbs_placement() {
  local profile=$1 cpus cpu places= first=1
  GAPBS_LAUNCH_ENV=(); GAPBS_PLACEMENT_FILE=
  [[ $profile == pin ]] || return 0
  cpus=${GAPBS_PIN_CPUS:?set GAPBS_PIN_CPUS for the pin profile}
  IFS=, read -ra pin_cpu_list <<<"$cpus"
  for cpu in "${pin_cpu_list[@]}"; do
    [[ $cpu =~ ^[0-9]+$ ]] || die "invalid GAPBS_PIN_CPUS entry: $cpu"
    ((first)) || places+=,; places+="{$cpu}"; first=0
  done
  GAPBS_LAUNCH_ENV=(env OMP_PROC_BIND=true "OMP_PLACES=$places" \
    "GOMP_CPU_AFFINITY=${cpus//,/ }" "OMP_WAIT_POLICY=${GAPBS_OMP_WAIT_POLICY:-passive}")
  GAPBS_PLACEMENT_FILE="gapbs-pin-placement.txt"
  if [[ ! -e $output/$GAPBS_PLACEMENT_FILE ]]; then
    printf 'GAPBS_PIN_CPUS=%s\nOMP_PROC_BIND=true\nOMP_PLACES=%s\nGOMP_CPU_AFFINITY=%s\nOMP_WAIT_POLICY=%s\n' \
      "$cpus" "$places" "${cpus//,/ }" "${GAPBS_OMP_WAIT_POLICY:-passive}" \
      >"$output/$GAPBS_PLACEMENT_FILE"
  fi
}

for scheduler in "${scheduler_list[@]}"; do
  scheduler_cas=$cas; [[ $scheduler == scx_* ]] && scheduler_cas=na
  activation_cas=$scheduler_cas; [[ $activation_cas == na ]] && activation_cas=unchanged
  activate_scheduler "$scheduler" "$activation_cas" 0
  for profile in "${profile_list[@]}"; do
    effective_profile=$profile
    [[ $profile != pin ]] || effective_profile=off
    # The tracepoint is diagnostic, not part of the performance path.
    assert_tmas_adapter "$effective_profile" "$trace_reps"; tmas_apply_profile "$effective_profile"
    gapbs_placement "$profile"
    capture_tmas_metadata "$output/meta-$scheduler-$scheduler_cas-$profile" "$scheduler" "$scheduler_cas" "$profile"
    for kernel in bfs pr; do
      if [[ $kernel == bfs ]]; then command=$GAPBS_BFS_CMD; comm=${GAPBS_BFS_COMM:-bfs}; else command=$GAPBS_PR_CMD; comm=${GAPBS_PR_COMM:-pr}; fi
      for load_pct in "${background_list[@]}"; do
        [[ $load_pct =~ ^(0|[1-9][0-9]?|100)$ ]] || die "invalid background percentage: $load_pct"
        cpu_count=${BACKGROUND_CPU_COUNT:-14}
        workers=$(( (cpu_count * load_pct + 50) / 100 ))
        for rep in $(seq 1 "$repetitions"); do
          tag="$scheduler-$scheduler_cas-$profile-$kernel-l$load_pct-r$rep"
          if ((workers > 0)); then
            load_command=${BACKGROUND_LOAD_CMD:-'stress-ng --cpu {workers} --cpu-method {method}'}
            load_command=${load_command//\{workers\}/$workers}
            load_command=${load_command//\{method\}/${BACKGROUND_CPU_METHOD:-matrixprod}}
            load_command=${load_command//\{cpus\}/${BACKGROUND_CPU_LIST:-0-13}}
            bash -lc "exec $load_command" >"$output/$tag.background.log" 2>&1 & load_pid=$!
          fi
          pid_file="$output/$tag.pid"
          start_ns=$(date +%s%N)
          if timeout --foreground --signal=TERM --kill-after=1s "${seconds}s" "${GAPBS_LAUNCH_ENV[@]}" \
            bash -c 'printf "%s\n" "$$" >"$1"; exec bash -lc "$2"' _ "$pid_file" "$command" \
            >"$output/$tag.stdout" 2>"$output/$tag.stderr"; then
            :
          else
            rc=$?; cleanup_trial
            case $rc in
              124|137)
                echo "GAPBS $tag exceeded ${seconds}s (exit $rc); reduce its iterations or graph size" >&2;;
              126)
                echo "GAPBS $tag could not execute its configured binary (exit 126): $command" >&2;;
              127)
                echo "GAPBS $tag command was not found (exit 127): $command" >&2;;
              *)
                echo "GAPBS $tag failed (exit $rc): $command" >&2;;
            esac
            echo "--- stderr (last 40 lines) ---" >&2
            tail -n 40 "$output/$tag.stderr" >&2 || true
            exit 1
          fi
          end_ns=$(date +%s%N)
          wall=$(awk -v a="$start_ns" -v b="$end_ns" 'BEGIN {printf "%.6f", (b-a)/1e9}')
          diagnostic_stdout=; decision_csv=; trace_txt=
          if ((rep <= trace_reps)); then
            event=$(tmas_trace_event)
            trace_args=(-e sched:sched_migrate_task -e sched:sched_switch -e sched:sched_wakeup -e sched:sched_process_fork)
            [[ -z $event ]] || trace_args+=(-e "$event")
            diagnostic_stdout="$tag.diagnostic.stdout"; decision_csv="$tag.decisions.csv"; trace_txt="$tag.trace.txt"
            diagnostic_pid_file="$output/$tag.diagnostic.pid"
            if ! sudo trace-cmd record -q -o "$output/$tag.dat" "${trace_args[@]}" -- \
              timeout --foreground --signal=TERM --kill-after=1s "${seconds}s" "${GAPBS_LAUNCH_ENV[@]}" \
              bash -c 'printf "%s\n" "$$" >"$1"; exec bash -lc "$2"' _ "$diagnostic_pid_file" "$command" \
              >"$output/$diagnostic_stdout" 2>"$output/$tag.diagnostic.stderr"; then
              echo "diagnostic GAPBS replay failed for $tag" >&2; exit 1
            fi
            sudo trace-cmd report -i "$output/$tag.dat" >"$output/$trace_txt"
            root_pid=$(<"$diagnostic_pid_file")
            target_pids=$(python3 "$here/extract_trace_pid_tree.py" "$output/$trace_txt" "$root_pid")
            python3 "$experiments_dir/scheduler-evaluation/parse_trace.py" \
              "$output/$trace_txt" "$output/$decision_csv" "$comm" "$target_pids"
          fi
          cleanup_trial
          printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
            "$tag" "$scheduler" "$scheduler_cas" "$profile" "$kernel" "$rep" \
            "$load_pct" "$workers" "$tag.stdout" "$tag.stderr" \
            "$diagnostic_stdout" "$decision_csv" "$trace_txt" "$wall" "$GAPBS_PLACEMENT_FILE" >>"$output/gapbs-manifest.csv"
        done
      done
    done
  done
  [[ $scheduler == scx_* ]] && deactivate_sched_ext 0
done
python3 "$here/analyze_gapbs.py" "$output"
echo "GAPBS results: $output"
