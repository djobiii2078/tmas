#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); source "$here/lib.sh"
schedulers=eevdf; cas=on; profiles=off,pin,full; services=redis,memcached; drivers=memtier
clients=1,10,100; pipelines=1,10,100; background=0,28,50,71,100; threads=4; seconds=30; reps=5
ratio=9:1; data_size=200; key_max=1000000; out="$here/results/services-$(date +%Y%m%d-%H%M%S)"; config=; dry=0
trace_reps=1; ssh_key=
usage() { cat <<EOF
usage: $0 --config FILE [options]
  --schedulers cfs,eevdf,scx_lavd,scx_pandemonium
  --cas on|off|unchanged --profiles off,pin,full,...
  --services redis,memcached --drivers memtier,ycsb
  --clients LIST --threads N --pipelines LIST --background-loads PERCENT_LIST
  --seconds N --repetitions N --ratio GET:SET --data-size N --key-max N
  --ssh-key FILE  private identity file for CLIENT_SSH
  --output DIR --quick --dry-run
  --diagnostic-trace-repetitions N  separately trace the first N repetitions per cell (default 1)

Run this script on the target/server. CLIENT_SSH and SERVER_ADDRESS in the
config select the load generator. An empty CLIENT_SSH runs the client locally.
The pipeline list applies only to memtier; YCSB is recorded once at pipeline=1.
EOF
}
while (($#)); do case $1 in
  --config) config=$2; shift 2;; --schedulers) schedulers=$2; shift 2;; --cas) cas=$2; shift 2;; --profiles) profiles=$2; shift 2;;
  --services) services=$2; shift 2;; --drivers) drivers=$2; shift 2;; --clients) clients=$2; shift 2;; --threads) threads=$2; shift 2;;
  --pipelines) pipelines=$2; shift 2;; --background-loads) background=$2; shift 2;; --seconds) seconds=$2; shift 2;;
  --repetitions) reps=$2; shift 2;; --ratio) ratio=$2; shift 2;; --data-size) data_size=$2; shift 2;; --key-max) key_max=$2; shift 2;;
  --ssh-key) ssh_key=$2; shift 2;;
  --diagnostic-trace-repetitions) trace_reps=$2; shift 2;;
  --output) out=$2; shift 2;; --quick) seconds=5; reps=1; clients=1; pipelines=1; background=0; services=redis; drivers=memtier; shift;;
  --dry-run) dry=1; shift;; -h|--help) usage; exit 0;; *) die "unknown argument: $1";; esac; done
[[ -n $config ]] || die "--config is required; start from example.env"
source "$config"; : "${SERVER_ADDRESS:?set SERVER_ADDRESS in the config}"
ssh_key=${ssh_key:-${CLIENT_SSH_KEY:-}}
if [[ -n $ssh_key ]]; then
  [[ -n ${CLIENT_SSH:-} ]] || die "--ssh-key/CLIENT_SSH_KEY requires a non-empty CLIENT_SSH"
  ssh_key=$(absolute_path "$ssh_key")
  [[ -f $ssh_key && -r $ssh_key ]] || die "SSH identity file is not readable: $ssh_key"
fi
export CLIENT_SSH_KEY="$ssh_key"
[[ $trace_reps =~ ^[0-9]+$ ]] || die "--diagnostic-trace-repetitions must be non-negative"
: "${MEMTIER_KEY_PATTERN:=Z:Z}"
: "${MEMTIER_KEY_ZIPF_EXP:=0.99}"
export MEMTIER_KEY_PATTERN MEMTIER_KEY_ZIPF_EXP
[[ -z ${MEMTIER_PREFILL_REQUESTS+x} ]] || export MEMTIER_PREFILL_REQUESTS
out=$(absolute_path "$out"); IFS=, read -ra scheduler_list <<<"$schedulers"; IFS=, read -ra profile_list <<<"$profiles"
IFS=, read -ra service_list <<<"$services"; IFS=, read -ra driver_list <<<"$drivers"; IFS=, read -ra client_list <<<"$clients"
IFS=, read -ra pipeline_list <<<"$pipelines"; IFS=, read -ra background_list <<<"$background"

if ((dry)); then
  for scheduler in "${scheduler_list[@]}"; do
    dry_cas=$cas; [[ $scheduler == scx_* ]] && dry_cas=unchanged
    activate_scheduler "$scheduler" "$dry_cas" 1
  done
  echo "+ matrix schedulers=$schedulers cas=$cas profiles=$profiles services=$services drivers=$drivers clients=$clients pipelines=$pipelines background_load_pct=$background reps=$reps"
  echo "+ remote client=${CLIENT_SSH:-local} target=$SERVER_ADDRESS duration=${seconds}s identity=${ssh_key:-ssh-default}"
  exit 0
fi
need python3; ((trace_reps == 0)) || need trace-cmd; mkdir -p "$out"
cat >"$out/workload-config.txt" <<EOF
memtier_key_pattern=${MEMTIER_KEY_PATTERN:-Z:Z}
memtier_key_zipf_exp=${MEMTIER_KEY_ZIPF_EXP:-0.99}
client_ssh=${CLIENT_SSH:-local}
client_ssh_key=${ssh_key:-ssh-default}
memtier_ratio=$ratio
memtier_data_size=$data_size
memtier_key_max=$key_max
ycsb_bin=${YCSB_BIN:-}
ycsb_redis_bin=${YCSB_REDIS_BIN:-${YCSB_BIN:-}}
ycsb_memcached_bin=${YCSB_MEMCACHED_BIN:-${YCSB_BIN:-}}
ycsb_workload_file=${YCSB_WORKLOAD_FILE:-}
ycsb_redis_workload_file=${YCSB_REDIS_WORKLOAD_FILE:-${YCSB_WORKLOAD_FILE:-}}
ycsb_memcached_workload_file=${YCSB_MEMCACHED_WORKLOAD_FILE:-${YCSB_WORKLOAD_FILE:-}}
background_load_pct=$background
background_cpu_method=${BACKGROUND_CPU_METHOD:-matrixprod}
redis_start_cmd=${REDIS_START_CMD:-}
redis_pin_cpus=${REDIS_PIN_CPUS:-}
redis_pin_thread_regex=${REDIS_PIN_THREAD_REGEX:-}
redis_pin_expected_threads=${REDIS_PIN_EXPECTED_THREADS:-}
redis_pin_custom_cmd=${REDIS_PIN_CMD:-}
memcached_start_cmd=${MEMCACHED_START_CMD:-}
memcached_pin_cpus=${MEMCACHED_PIN_CPUS:-}
memcached_pin_thread_regex=${MEMCACHED_PIN_THREAD_REGEX:-}
memcached_pin_expected_threads=${MEMCACHED_PIN_EXPECTED_THREADS:-}
memcached_pin_custom_cmd=${MEMCACHED_PIN_CMD:-}
EOF
snapshot="$out/sysctl-before.txt"; tmas_snapshot "$snapshot"
server_pid=; load_pid=; metric_pid=
cleanup_trial() {
  [[ -z ${metric_pid:-} ]] || { kill "$metric_pid" 2>/dev/null || true; wait "$metric_pid" 2>/dev/null || true; }
  [[ -z ${load_pid:-} ]] || { kill "$load_pid" 2>/dev/null || true; wait "$load_pid" 2>/dev/null || true; }
  [[ -z ${server_pid:-} ]] || { kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true; }
  metric_pid=; load_pid=; server_pid=
}
cleanup_all() { cleanup_trial; tmas_restore "$snapshot" || true; deactivate_sched_ext 0 || true; }
trap cleanup_all EXIT INT TERM

run_logged() {
  local stdout=$1 stderr=$2 description=$3 rc
  shift 3
  if "$@" >"$stdout" 2>"$stderr"; then
    return 0
  else
    rc=$?
    echo "error: $description failed with exit status $rc" >&2
    echo "stderr: $stderr" >&2
    if [[ -s $stderr ]]; then
      echo "--- last 40 stderr lines ---" >&2
      tail -n 40 "$stderr" >&2
      echo "--- end stderr ---" >&2
    fi
    return "$rc"
  fi
}

printf 'run_id,scheduler,cas,tmas_profile,service,driver,rep,clients,threads,pipeline,background_load_pct,background_workers,background_workload,client_output,diagnostic_client_output,decision_csv,pidstat_file,placement_log\n' >"$out/manifest.csv"

start_service() {
  local service=$1 log=$2 command port
  if [[ $service == redis ]]; then command=${REDIS_START_CMD:?set REDIS_START_CMD}; port=${REDIS_PORT:-6379};
  else command=${MEMCACHED_START_CMD:?set MEMCACHED_START_CMD}; port=${MEMCACHED_PORT:-11211}; fi
  bash -lc "exec $command" >"$log" 2>&1 & server_pid=$!
  sleep "${SERVICE_STARTUP_SECONDS:-2}"
  kill -0 "$server_pid" 2>/dev/null || die "$service failed to start; inspect $log"
  service_port=$port
}

apply_service_pinning() {
  local service=$1 pid=$2 log=$3 cpus regex expected custom
  local -a args
  if [[ $service == redis ]]; then
    cpus=${REDIS_PIN_CPUS:?set REDIS_PIN_CPUS for the pin profile}
    regex=${REDIS_PIN_THREAD_REGEX:-'^io_thd_[0-9]+$'}
    expected=${REDIS_PIN_EXPECTED_THREADS:-}
    custom=${REDIS_PIN_CMD:-}
  else
    cpus=${MEMCACHED_PIN_CPUS:?set MEMCACHED_PIN_CPUS for the pin profile}
    regex=${MEMCACHED_PIN_THREAD_REGEX:-'^mc-worker$'}
    expected=${MEMCACHED_PIN_EXPECTED_THREADS:-}
    custom=${MEMCACHED_PIN_CMD:-}
  fi
  if [[ -n $custom ]]; then
    custom=${custom//\{pid\}/$pid}; custom=${custom//\{cpus\}/$cpus}; custom=${custom//\{log\}/$log}
    printf 'custom_command=%s\n' "$custom" >"$log.command"
    bash -lc "$custom"
    [[ -s $log ]] || die "custom pin command did not produce its required placement log: $log"
  else
    args=(--pid "$pid" --service "$service" --cpus "$cpus" --thread-regex "$regex" --log "$log")
    [[ -z $expected ]] || args+=(--expected "$expected")
    "$here/pin_service_threads.sh" "${args[@]}"
  fi
}

for scheduler in "${scheduler_list[@]}"; do
  scheduler_cas=$cas
  [[ $scheduler == scx_* ]] && scheduler_cas=na
  activation_cas=$scheduler_cas; [[ $activation_cas == na ]] && activation_cas=unchanged
  activate_scheduler "$scheduler" "$activation_cas" 0
  for profile in "${profile_list[@]}"; do
    effective_profile=$profile
    [[ $profile != pin ]] || effective_profile=off
    # Raw performance runs do not depend on the decision tracepoint.  Require
    # it only when the caller explicitly requests diagnostic trace replays.
    assert_tmas_adapter "$effective_profile" "$trace_reps"; tmas_apply_profile "$effective_profile"
    capture_tmas_metadata "$out/meta-$scheduler-$scheduler_cas-$profile" "$scheduler" "$scheduler_cas" "$profile"
    for service in "${service_list[@]}"; do
      for driver in "${driver_list[@]}"; do
        driver_pipeline_list=("${pipeline_list[@]}")
        [[ $driver != ycsb ]] || driver_pipeline_list=(1)
        for load_pct in "${background_list[@]}"; do
          [[ $load_pct =~ ^(0|[1-9][0-9]?|100)$ ]] || die "background load must be an integer percentage in [0,100]: $load_pct"
          background_cpu_count=${BACKGROUND_CPU_COUNT:-14}
          workers=$(( (background_cpu_count * load_pct + 50) / 100 ))
          workload=${BACKGROUND_CPU_METHOD:-matrixprod}
          for nclients in "${client_list[@]}"; do
            for pipeline in "${driver_pipeline_list[@]}"; do
              for rep in $(seq 1 "$reps"); do
                tag="$scheduler-$scheduler_cas-$profile-$service-$driver-l$load_pct-c$nclients-p$pipeline-r$rep"
                start_service "$service" "$out/$tag.server.log"; port=$service_port
                placement_log=
                if [[ $profile == pin ]]; then
                  placement_log="$tag.placement.txt"
                  apply_service_pinning "$service" "$server_pid" "$out/$placement_log"
                fi
                if [[ ${PREFILL_DATASET:-1} == 1 ]]; then
                  run_logged "$out/$tag.preload" "$out/$tag.preload.stderr" \
                    "$tag dataset prefill" \
                    env YCSB_BIN="${YCSB_BIN:-}" YCSB_REDIS_BIN="${YCSB_REDIS_BIN:-}" YCSB_MEMCACHED_BIN="${YCSB_MEMCACHED_BIN:-}" YCSB_REDIS_BINDING="${YCSB_REDIS_BINDING:-redis}" YCSB_MEMCACHED_BINDING="${YCSB_MEMCACHED_BINDING:-memcached}" YCSB_WORKLOAD_FILE="${YCSB_WORKLOAD_FILE:-}" YCSB_REDIS_WORKLOAD_FILE="${YCSB_REDIS_WORKLOAD_FILE:-}" YCSB_MEMCACHED_WORKLOAD_FILE="${YCSB_MEMCACHED_WORKLOAD_FILE:-}" YCSB_RECORDS="${YCSB_RECORDS:-1000000}" YCSB_OPERATIONS="${YCSB_OPERATIONS:-1000000}" \
                    "$here/launch_client.sh" "${CLIENT_SSH:-}" "$here/remote_client.sh" "$service" "$driver" "$SERVER_ADDRESS" "$port" "$nclients" "$threads" "$pipeline" "$seconds" "$ratio" "$data_size" "$key_max" load \
                    || exit $?
                fi
                if ((workers>0)); then
                  load_command=${BACKGROUND_LOAD_CMD:-'stress-ng --cpu {workers} --cpu-method {method}'}
                  load_command=${load_command//\{workers\}/$workers}; load_command=${load_command//\{method\}/$workload}
                  load_command=${load_command//\{cpus\}/${BACKGROUND_CPU_LIST:-0-13}}
                  bash -lc "exec $load_command" >"$out/$tag.background.log" 2>&1 & load_pid=$!
                fi
                if command -v pidstat >/dev/null; then pidstat -h -r -u -w -p "$server_pid" 1 >"$out/$tag.pidstat" & metric_pid=$!; fi
                cp /proc/net/dev "$out/$tag.net-before"
                server_tids=$(printf '%s\n' /proc/"$server_pid"/task/* | awk -F/ '{print $NF}' | paste -sd, -)
                client_cmd=(env "YCSB_BIN=${YCSB_BIN:-}" "YCSB_REDIS_BIN=${YCSB_REDIS_BIN:-}" "YCSB_MEMCACHED_BIN=${YCSB_MEMCACHED_BIN:-}" "YCSB_REDIS_BINDING=${YCSB_REDIS_BINDING:-redis}" "YCSB_MEMCACHED_BINDING=${YCSB_MEMCACHED_BINDING:-memcached}" "YCSB_WORKLOAD_FILE=${YCSB_WORKLOAD_FILE:-}" "YCSB_REDIS_WORKLOAD_FILE=${YCSB_REDIS_WORKLOAD_FILE:-}" "YCSB_MEMCACHED_WORKLOAD_FILE=${YCSB_MEMCACHED_WORKLOAD_FILE:-}" "YCSB_RECORDS=${YCSB_RECORDS:-1000000}" "YCSB_OPERATIONS=${YCSB_OPERATIONS:-1000000}" \
                  "$here/launch_client.sh" "${CLIENT_SSH:-}" "$here/remote_client.sh" "$service" "$driver" "$SERVER_ADDRESS" "$port" "$nclients" "$threads" "$pipeline" "$seconds" "$ratio" "$data_size" "$key_max" run)
                # The reported client run is trace-free. A separate replay is
                # traced only for scheduler-decision diagnostics.
                run_logged "$out/$tag.client" "$out/$tag.client.stderr" \
                  "$tag measured client run" "${client_cmd[@]}" || exit $?
                diagnostic_client=; decision_csv=
                if ((rep <= trace_reps)); then
                  event=$(tmas_trace_event); trace_args=(-e sched:sched_migrate_task -e sched:sched_switch -e sched:sched_wakeup); [[ -z $event ]] || trace_args+=(-e "$event")
                  diagnostic_client="$tag.diagnostic.client"; decision_csv="$tag.decisions.csv"
                  sudo trace-cmd record -q -o "$out/$tag.dat" "${trace_args[@]}" -- "${client_cmd[@]}" >"$out/$diagnostic_client" 2>"$out/$tag.diagnostic.stderr"
                  sudo trace-cmd report -i "$out/$tag.dat" >"$out/$tag.trace.txt"
                  python3 "$experiments_dir/scheduler-evaluation/parse_trace.py" "$out/$tag.trace.txt" "$out/$decision_csv" "$service" "$server_tids"
                fi
                cp /proc/net/dev "$out/$tag.net-after"
                cleanup_trial
                printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' "$tag" "$scheduler" "$scheduler_cas" "$profile" "$service" "$driver" "$rep" "$nclients" "$threads" "$pipeline" "$load_pct" "$workers" "$workload" "$tag.client" "$diagnostic_client" "$decision_csv" "$tag.pidstat" "$placement_log" >>"$out/manifest.csv"
              done
            done
          done
        done
      done
    done
  done
  [[ $scheduler == scx_* ]] && deactivate_sched_ext 0
done
python3 "$here/analyze_services.py" "$out"
if python3 -c 'import matplotlib' 2>/dev/null; then python3 "$here/plot_results.py" "$out"; else echo "note: install matplotlib to generate summary plots" >&2; fi
echo "TMAS service results: $out"
