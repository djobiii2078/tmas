#!/usr/bin/env bash
set -euo pipefail
[[ $# -ge 10 ]] || { echo "usage: remote_client.sh SERVICE DRIVER HOST PORT CLIENTS THREADS PIPELINE SECONDS RATIO DATA_SIZE [KEY_MAX] [load|run]" >&2; exit 2; }
service=$1 driver=$2 host=$3 port=$4 clients=$5 threads=$6 pipeline=$7 seconds=$8 ratio=$9 data_size=${10}; key_max=${11:-1000000}; phase=${12:-run}

case $driver in
  memtier)
    command -v memtier_benchmark >/dev/null || { echo "memtier_benchmark missing" >&2; exit 2; }
    tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT
    protocol=redis; [[ $service == memcached ]] && protocol=memcache_text
    common=(--server "$host" --port "$port" --protocol "$protocol" --data-size "$data_size" --key-maximum "$key_max" --distinct-client-seed --json-out-file "$tmp")
    if [[ $phase == load ]]; then
      # Parallel sequential streams cover the key range during prefill.  A
      # random/Zipf prefill can repeatedly overwrite hot keys and leave holes.
      memtier_benchmark "${common[@]}" --clients 1 --threads 1 --pipeline 32 \
        --key-pattern P:P --ratio 1:0 \
        --requests "${MEMTIER_PREFILL_REQUESTS:-$key_max}"
    else
      key_pattern=${MEMTIER_KEY_PATTERN:-Z:Z}
      key_zipf_exp=${MEMTIER_KEY_ZIPF_EXP:-0.99}
      key_args=(--key-pattern "$key_pattern")
      if [[ $key_pattern == *Z* ]]; then
        # Some memtier releases return nonzero for --help.  Capture their text
        # independently so neither that status nor a grep-induced SIGPIPE can
        # turn a supported option into a false negative under pipefail.
        memtier_help=$(memtier_benchmark --help 2>&1 || true)
        grep -- '--key-zipf-exp' <<<"$memtier_help" >/dev/null || {
          echo "memtier_benchmark lacks Zipf support (--key-zipf-exp); upgrade it or set MEMTIER_KEY_PATTERN=R:R" >&2
          exit 2
        }
        key_args+=(--key-zipf-exp "$key_zipf_exp")
      fi
      memtier_benchmark "${common[@]}" "${key_args[@]}" \
        --clients "$clients" --threads "$threads" --pipeline "$pipeline" \
        --test-time "$seconds" --ratio "$ratio"
    fi
    cat "$tmp"
    ;;
  ycsb)
    if [[ $service == redis ]]; then
      ycsb_bin=${YCSB_REDIS_BIN:-${YCSB_BIN:-}}
      workload=${YCSB_REDIS_WORKLOAD_FILE:-${YCSB_WORKLOAD_FILE:-}}
      binding=${YCSB_REDIS_BINDING:-redis}
      connection=(-p "redis.host=$host" -p "redis.port=$port")
    elif [[ $service == memcached ]]; then
      ycsb_bin=${YCSB_MEMCACHED_BIN:-${YCSB_BIN:-}}
      workload=${YCSB_MEMCACHED_WORKLOAD_FILE:-${YCSB_WORKLOAD_FILE:-}}
      binding=${YCSB_MEMCACHED_BINDING:-memcached}
      # The upstream Memcached binding accepts one comma-separated
      # memcached.hosts property. It does not consume memcached.host/port.
      connection=(-p "memcached.hosts=$host:$port")
    else
      echo "YCSB does not support service: $service" >&2
      exit 2
    fi
    [[ -n $ycsb_bin ]] || {
      echo "set YCSB_${service^^}_BIN (or the shared YCSB_BIN fallback) on the client" >&2
      exit 2
    }
    [[ -x $ycsb_bin ]] || { echo "YCSB executable missing or not executable for $service: $ycsb_bin" >&2; exit 2; }
    [[ -n $workload ]] || workload=$(dirname "$(dirname "$ycsb_bin")")/workloads/workloada
    [[ -r $workload ]] || { echo "YCSB workload file missing for $service: $workload" >&2; exit 2; }
    # Workload A is update-heavy enough to exercise shared writable state. The
    # record/operation counts are explicit so trials are comparable.
    records=${YCSB_RECORDS:-1000000}; operations=${YCSB_OPERATIONS:-1000000}
    if [[ $phase == load ]]; then
      "$ycsb_bin" load "$binding" -P "$workload" -p recordcount="$records" \
        -p operationcount="$operations" "${connection[@]}"
    else
      "$ycsb_bin" run "$binding" -P "$workload" -p recordcount="$records" \
        -p operationcount="$operations" "${connection[@]}" \
        -p maxexecutiontime="$seconds" -threads "$((clients*threads))"
    fi
    ;;
  *) echo "unknown driver $driver" >&2; exit 2;;
esac
