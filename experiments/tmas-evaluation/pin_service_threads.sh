#!/usr/bin/env bash
set -euo pipefail

pid= service= cpus= regex= expected= wait_seconds=5 log=/dev/stdout
usage() {
  echo "usage: $0 --pid PID --service redis|memcached --cpus 0,1,... [--thread-regex REGEX --expected N --wait-seconds N --log FILE]"
}
while (($#)); do case $1 in
  --pid) pid=$2; shift 2;; --service) service=$2; shift 2;; --cpus) cpus=$2; shift 2;;
  --thread-regex) regex=$2; shift 2;; --expected) expected=$2; shift 2;;
  --wait-seconds) wait_seconds=$2; shift 2;; --log) log=$2; shift 2;;
  -h|--help) usage; exit 0;; *) usage >&2; exit 2;; esac; done
[[ $pid =~ ^[1-9][0-9]*$ && -d /proc/$pid/task ]] || { echo "invalid or dead --pid" >&2; exit 2; }
[[ $service == redis || $service == memcached ]] || { echo "invalid --service" >&2; exit 2; }
[[ -n $cpus ]] || { echo "--cpus is required" >&2; exit 2; }
[[ -n $regex ]] || { [[ $service == redis ]] && regex='^io_thd_[0-9]+$' || regex='^mc-worker$'; }
IFS=, read -ra cpu_list <<<"$cpus"
for cpu in "${cpu_list[@]}"; do [[ $cpu =~ ^[0-9]+$ ]] || { echo "invalid CPU '$cpu'" >&2; exit 2; }; done
[[ -z $expected || $expected =~ ^[1-9][0-9]*$ ]] || { echo "invalid --expected" >&2; exit 2; }

declare -a tids=()
deadline=$((SECONDS + wait_seconds))
last_count=-1
stable_checks=0
while :; do
  tids=()
  for task in /proc/"$pid"/task/*; do
    [[ -r $task/comm ]] || continue
    comm=$(<$task/comm)
    [[ $comm =~ $regex ]] && tids+=("${task##*/}")
  done
  count=${#tids[@]}
  # An explicit expected count lets a known configuration proceed as soon as
  # it is ready.  Otherwise, or when the service creates a different number
  # of workers, accept a non-empty set after it remains stable for 0.5 s.
  [[ -n $expected && $count -eq $expected ]] && break
  if ((count > 0 && count == last_count)); then
    ((stable_checks += 1))
  else
    stable_checks=0
  fi
  ((stable_checks >= 5)) && break
  ((SECONDS >= deadline)) && {
    printf 'found no stable %s thread set matching %q within %ss\n' "$service" "$regex" "$wait_seconds" >&2
    for task in /proc/"$pid"/task/*; do [[ -r $task/comm ]] && printf '%s %s\n' "${task##*/}" "$(<$task/comm)" >&2; done
    exit 1
  }
  last_count=$count
  sleep 0.1
done
mapfile -t tids < <(printf '%s\n' "${tids[@]}" | sort -n)
thread_count=${#tids[@]}
cpu_count=${#cpu_list[@]}
((thread_count > 0)) || { echo "no $service threads match $regex" >&2; exit 1; }
if ((thread_count > cpu_count)); then
  printf 'cannot pin %d matching %s threads one-to-one: only %d CPUs were provided (%s)\n' \
    "$thread_count" "$service" "$cpu_count" "$cpus" >&2
  exit 1
fi
if [[ -n $expected && $thread_count -ne $expected ]]; then
  printf 'note: discovered %d %s threads (configured expectation: %d); using the discovered set\n' \
    "$thread_count" "$service" "$expected" >&2
fi
if ((thread_count < cpu_count)); then
  printf 'note: discovered %d %s threads for %d CPUs; %d trailing CPUs will remain unused\n' \
    "$thread_count" "$service" "$cpu_count" "$((cpu_count - thread_count))" >&2
fi
mkdir -p "$(dirname "$log")"
{
  printf 'service=%s\npid=%s\nthread_regex=%s\nconfigured_expected=%s\ndiscovered_threads=%s\ncpus=%s\nprovided_cpus=%s\nused_cpus=%s\n' \
    "$service" "$pid" "$regex" "${expected:-auto}" "$thread_count" "$cpus" "$cpu_count" "$thread_count"
  for index in "${!tids[@]}"; do
    tid=${tids[$index]}; cpu=${cpu_list[$index]}; comm=$(</proc/"$pid"/task/"$tid"/comm)
    printf 'command=taskset -pc %s %s\n' "$cpu" "$tid"
    taskset -pc "$cpu" "$tid"
    effective=$(awk '/^Cpus_allowed_list:/{print $2}' /proc/"$pid"/task/"$tid"/status)
    [[ $effective == "$cpu" ]] || { echo "affinity verification failed for TID $tid: $effective" >&2; exit 1; }
    printf 'thread=%s comm=%s cpu=%s effective=%s\n' "$tid" "$comm" "$cpu" "$effective"
  done
} >"$log"
