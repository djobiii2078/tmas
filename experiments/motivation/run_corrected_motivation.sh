#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=${SRC_CPU:-0}; dst=${DST_CPU:-1}; peer=${PEER_CPU:-2}
warmup=${WARMUP_MS:-2000}; measure=${MEASURE_MS:-2000}; window=${WINDOW_US:-1000}
reps=${REPETITIONS:-20}; hot_bytes=${HOT_BYTES:-262144}
loads=(${LOADS:-0 1 2 4}); modes=(${MODES:-hot compute shared})
out=${OUT_DIR:-results/corrected-$(date +%Y%m%d-%H%M%S)}
trace=${TRACE_LINUX:-0}
mkdir -p "$out"; make -C "$here" cache_opportunity
printf 'rep,mode,load,placement,file\n' >"$out/manifest.csv"

for rep in $(seq 1 "$reps"); do
  for mode in "${modes[@]}"; do
    for load in "${loads[@]}"; do
      # Rotate order to avoid systematically giving one placement a thermal/frequency advantage.
      case $(((rep + load) % 3)) in
        0) placements=(stay move linux);; 1) placements=(move linux stay);; 2) placements=(linux stay move);;
      esac
      for placement in "${placements[@]}"; do
        tag="r${rep}-${mode}-l${load}-${placement}"
        csv="$out/$tag.csv"
        cmd=("$here/cache_opportunity" --src "$src" --dst "$dst" --peer "$peer"
             --load "$load" --warmup-ms "$warmup" --measure-ms "$measure"
             --window-us "$window" --hot-bytes "$hot_bytes" --mode "$mode"
             --placement "$placement")
        if [[ $trace == 1 && $placement == linux ]]; then
          command -v trace-cmd >/dev/null || { echo "trace-cmd required for TRACE_LINUX=1" >&2; exit 2; }
          sudo trace-cmd record -q -o "$out/$tag.dat" -e sched:sched_migrate_task -- "${cmd[@]}" >"$csv"
          sudo trace-cmd report -i "$out/$tag.dat" >"$out/$tag.trace.txt"
        else
          "${cmd[@]}" >"$csv"
        fi
        printf '%s,%s,%s,%s,%s\n' "$rep" "$mode" "$load" "$placement" "${csv##*/}" >>"$out/manifest.csv"
      done
    done
  done
done
python3 "$here/analyze_opportunity.py" "$out"
python3 "$here/plot_opportunity.py" "$out"
echo "corrected motivation results: $out"

