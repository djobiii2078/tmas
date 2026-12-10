#!/usr/bin/env bash
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"

required=(
  README.md
  requirements.txt
  kernel-patches/Makefile
  kernel-patches/0001-tmas-linux-7.3.6-eevdf-and-sched-ext.patch
  kernel-patches/0004-tmas-supported-rule-7.3.6.patch
  kernel-patches/0005-tmas-skylakex-private-read-and-tracing-7.3.6.patch
  kernel-patches/0009-tmas-broadwell-x-private-read-7.3.6.patch
  kernel-patches/0010-tmas-wait-reduction-7.3.6.patch
  kernel-patches/0008-sched-cache-nice-tries-override-7.3.6.patch
  kernel-patches/0002-linux-7.3.6-stock-migration-cost-sysctl.patch
  kernel-patches/arm/0001-sched-add-SCAM-migration-admission-for-arm64.patch
  kernel-patches/arm/Makefile
  kernel-patches/arm/README.md
  experiments/motivation/cache_opportunity.c
  experiments/tmas-evaluation/run_micro_matrix.sh
  experiments/metric-tournament/run_metric_tournament.sh
  experiments/osdi-evaluation/run_constructed_oracle.sh
  experiments/osdi-final/run_application_matrix.sh
  experiments/osdi-final/process_results.sh
  experiments/scheduler-evaluation/parse_trace.py
  config/lab.env.example
)

for path in "${required[@]}"; do
  [[ -f $path ]] || { echo "missing required file: $path" >&2; exit 1; }
done

while IFS= read -r -d '' script; do
  bash -n "$script"
done < <(find experiments scripts -type f -name '*.sh' -print0)

python3 - "$root" <<'PY'
import ast
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
for path in sorted((root / "experiments").rglob("*.py")):
    ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
PY

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cc_flags=(-O2 -Wall -Wextra -pthread)
for src in experiments/motivation/*.c experiments/metric-tournament/*.c \
           experiments/tmas-evaluation/*.c; do
  [[ -f $src ]] || continue
  cc "${cc_flags[@]}" "$src" -o "$tmp/$(basename "${src%.c}")"
done

while IFS= read -r -d '' patch; do
  grep -q '^diff --git ' "$patch" || {
    echo "not a Git-style patch: $patch" >&2
    exit 1
  }
done < <(find kernel-patches -type f -name '*.patch' -print0)

if find . -type d -name __pycache__ -print -quit | grep -q .; then
  echo 'artifact contains a Python cache directory' >&2
  exit 1
fi

if find experiments -type f \( -name '*.o' -o -name '*.so' -o -name '*.pyc' \) \
    -print -quit | grep -q .; then
  echo 'artifact contains generated object/cache files' >&2
  exit 1
fi

while IFS= read -r -d '' file; do
  case "$file" in
    *.sh|*.py) continue ;;
  esac
  if file "$file" | grep -Eq 'ELF|executable'; then
    echo "artifact contains a generated executable: $file" >&2
    exit 1
  fi
done < <(find experiments -type f -print0)

echo "artifact check passed ($(find . -type f | wc -l) files)"
