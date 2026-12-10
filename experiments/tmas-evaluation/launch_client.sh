#!/usr/bin/env bash
set -euo pipefail
[[ $# -ge 3 ]] || { echo "usage: launch_client.sh SSH_TARGET REMOTE_SCRIPT ARGS..." >&2; exit 2; }
target=$1; script=$2; shift 2
if [[ -n $target ]]; then
  ssh_args=()
  if [[ -n ${CLIENT_SSH_KEY:-} ]]; then
    [[ -f $CLIENT_SSH_KEY && -r $CLIENT_SSH_KEY ]] || {
      echo "SSH identity file is not readable: $CLIENT_SSH_KEY" >&2; exit 2; }
    ssh_args=(-i "$CLIENT_SSH_KEY" -o IdentitiesOnly=yes)
  fi
  ssh "${ssh_args[@]}" "$target" env "YCSB_BIN=${YCSB_BIN:-}" \
    "YCSB_REDIS_BIN=${YCSB_REDIS_BIN:-}" "YCSB_MEMCACHED_BIN=${YCSB_MEMCACHED_BIN:-}" \
    "YCSB_REDIS_BINDING=${YCSB_REDIS_BINDING:-redis}" "YCSB_MEMCACHED_BINDING=${YCSB_MEMCACHED_BINDING:-memcached}" \
    "YCSB_WORKLOAD_FILE=${YCSB_WORKLOAD_FILE:-}" \
    "YCSB_REDIS_WORKLOAD_FILE=${YCSB_REDIS_WORKLOAD_FILE:-}" \
    "YCSB_MEMCACHED_WORKLOAD_FILE=${YCSB_MEMCACHED_WORKLOAD_FILE:-}" \
    "YCSB_RECORDS=${YCSB_RECORDS:-1000000}" "YCSB_OPERATIONS=${YCSB_OPERATIONS:-1000000}" \
    "MEMTIER_PREFILL_REQUESTS=${MEMTIER_PREFILL_REQUESTS:-}" \
    "MEMTIER_KEY_PATTERN=${MEMTIER_KEY_PATTERN:-Z:Z}" \
    "MEMTIER_KEY_ZIPF_EXP=${MEMTIER_KEY_ZIPF_EXP:-0.99}" \
    bash -s -- "$@" <"$script"
else
  "$script" "$@"
fi
