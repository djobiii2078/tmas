#!/usr/bin/env bash
set -euo pipefail
baseline=; tmas=
while (($#)); do case $1 in
  --baseline-vmlinux) baseline=$2; shift 2;; --tmas-vmlinux) tmas=$2; shift 2;;
  -h|--help) echo "usage: $0 --baseline-vmlinux PATH --tmas-vmlinux PATH"; exit 0;;
  *) echo "unknown argument: $1" >&2; exit 2;; esac; done
[[ -r $baseline && -r $tmas ]] || { echo "both unstripped vmlinux files are required" >&2; exit 2; }
command -v pahole >/dev/null || { echo "pahole is required" >&2; exit 2; }
size_of() { pahole -C task_struct "$1" | awk '/\/\* size: [0-9]+/{gsub(/[^0-9]/,"",$3); print $3; exit}'; }
base_size=$(size_of "$baseline"); tmas_size=$(size_of "$tmas")
[[ $base_size =~ ^[0-9]+$ && $tmas_size =~ ^[0-9]+$ ]] || { echo "could not parse task_struct size" >&2; exit 1; }
printf 'baseline_task_struct_bytes=%s\ntmas_task_struct_bytes=%s\ndelta_bytes_per_task=%s\n' \
  "$base_size" "$tmas_size" "$((tmas_size-base_size))"
