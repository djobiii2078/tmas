# TMAS OSDI evaluation harness

This directory implements the pre-registered matrix for the paper's remaining
research questions. It separates the **base scheduler**, Linux cache-aware
scheduling (**CAS**), and **TMAS migration admission** in every result row.
Raw results are never overwritten by an analysis script.

The corrected supported ABI exposes `sched_tmas_decision` with raw
`l1_replacements`, `l2_demand_hits`, benefit, and cost components. The harness
accepts `sched_scam_decision` only for the legacy ABI and refuses a supported
cache-enabled run when the PMU backend or TMAS tracepoint is absent.

## 1. Controlled decisions and mechanism ablations

Research question: for a measured migration opportunity, does TMAS choose the
same action as a paired forced-stay/forced-move oracle, and which mechanisms
contribute to that result?

```bash
sudo ./run_micro_matrix.sh \
  --config ./my-lab.env \
  --scheduler eevdf --cas on \
  --src 0 --dst 2 --peer 4 \
  --profiles off,observe,full,no-cache,no-fixed-cost,no-memory,block-memory,memory-1,memory-3,memory-5,memory-10 \
  --modes hot,compute,shared \
  --load-pairs 0:0,1:0,2:1,4:2,4:3,4:4,6:5,8:7 \
  --repetitions 20 --output results/micro-eevdf-cas
```

Each `SRC:DST` pair is the number of continuously runnable background threads
pinned to the source and destination CPU. Both forced oracle placements and
the policy placement use the identical pair. Source-only `--loads 0,1,2,4`
remains accepted as shorthand for `--load-pairs 0:0,1:0,2:0,4:0`, but that
easy idle-destination experiment provides few decisions near the admission
boundary.

Run CFS and EEVDF in separate boots unless your lab orchestration can switch
kernels. `CFS_ACTIVATE_CMD` and `EEVDF_ACTIVATE_CMD` should at least assert the
expected `uname -r`; merely passing `--scheduler` does not change Linux's fair
scheduler. The output `micro-trials.csv` reports the measured oracle, policy
action, harmful moves, missed beneficial moves, and regret. `micro-summary.csv`
adds candidate, accepted, blocked, memoized, and actual migration counts.

The `off` profile is Linux without TMAS. `observe` measures predictions without
enforcement. The remaining profiles are real runtime ablations from
`profiles.tsv`, not post-processed trace simulations. The runner snapshots and
restores every sysctl even when interrupted.

`policy-summary.csv` reports absolute stay, move, policy, and oracle throughput,
plus policy/oracle efficiency and policy-versus-placement deltas. After Linux
and another policy are present, `policy-performance-comparison.csv` performs a
matched comparison against Linux. It reports the geometric-mean raw throughput
ratio, a bootstrap confidence interval, forced-oracle throughput drift, and the
change in oracle-normalized efficiency. Use the raw ratio as the performance
result only when forced-oracle drift is small; otherwise the normalized
efficiency delta is the defensible admission result.

## 2. Cache-pressure signal validation

Research question: does the architecture-specific signal distinguish
coherence-producing patterns from private/read-only/streaming controls, scale
with intensity, remain attributable to the measured task, and predict the
incremental cost rather than generic activity?

```bash
sudo ./run_cache_signal_matrix.sh --arch x86_64 --event r04d2 \
  --pairs smt:0:1,same-llc:0:2,cross-llc:0:16,cross-numa:0:32 \
  --repetitions 20 --seconds 5 --output results/signal-x86

sudo ./run_cache_signal_matrix.sh --arch aarch64 --event r48 \
  --pairs same-llc:0:1,cross-llc:0:32,cross-numa:0:64 \
  --repetitions 20 --seconds 5 --output results/signal-arm
```

`r48` is the raw encoding for the evaluated Arm `L1D_CACHE_INVAL` event;
confirm it against that processor's PMU manual. Likewise, `r04d2` is specific
to the supplied x86 platform. TMAS counter tracking is disabled while `perf`
owns the PMU. `cache-signal-summary.csv` reports topology-specific selectivity
AUC and correlation, while `cache-signal-samples.csv` retains normalized raw
samples. These scores are screening evidence; the paper should also report
attribution error and the incremental full-versus-no-cache decision result from
the controlled matrix.

## 3. Redis and Memcached under remote load

Research question: does migration admission improve throughput/tail latency
within each scheduler, and does it compose with Linux CAS and two structurally
different sched_ext policies?

Copy `example.env` to a machine-specific file. Run the orchestrator on the
server/target and install `memtier_benchmark` and/or YCSB on `CLIENT_SSH`.
Set `CLIENT_SSH_KEY` in that file or pass `--ssh-key FILE` when the client
requires an explicit private identity. The command-line value takes precedence
and is passed to `ssh` with `IdentitiesOnly=yes`.
If the Redis and Memcached bindings come from different YCSB installations,
set `YCSB_REDIS_BIN` and `YCSB_MEMCACHED_BIN`; each overrides the shared
`YCSB_BIN` fallback. The analogous service-specific workload-file variables
are `YCSB_REDIS_WORKLOAD_FILE` and `YCSB_MEMCACHED_WORKLOAD_FILE`.
The paper configuration sets `MEMTIER_KEY_PATTERN=Z:Z` and
`MEMTIER_KEY_ZIPF_EXP=0.99`; the remote runner fails early when that memtier
build lacks Zipf support.  Prefill uses `P:P` to cover the full key range.
`workload-config.txt` records the effective distribution and request mix.

```bash
sudo ./run_service_matrix.sh --config ./my-lab.env \
  --schedulers eevdf --cas on \
  --profiles off,pin,full \
  --services redis,memcached --drivers memtier,ycsb \
  --clients 1,10,100 --threads 4 --pipelines 1,10,100 \
  --background-loads 0,28,50,71,100 --seconds 10 --repetitions 10 \
  --output results/services-main
```

The five background settings are percentages of the configured 14 target CPUs,
not opaque worker labels: they map to 0, 4, 7, 10, and 14 continuously runnable
`stress-ng --cpu-method matrixprod` workers. Set `BACKGROUND_CPU_COUNT`,
`BACKGROUND_CPU_LIST`, and `BACKGROUND_CPU_METHOD` in the site configuration;
the manifest records both the requested percentage and realized worker count.

The application profile `pin` first applies TMAS `off`, then reproduces the
service-specific baseline. Memcached's orchestrator and `mc-worker` threads are
mapped one-to-one to `MEMCACHED_PIN_CPUS`; only Redis `io_thd_*` helpers are
mapped to `REDIS_PIN_CPUS`, leaving command execution and background threads
unpinned. The expected thread count must equal the number of CPUs. The runner
aborts on a missing thread or failed affinity verification and records every
effective `taskset -pc` command in `*.placement.txt`. If an older artifact used
a custom command, preserve it verbatim in `REDIS_PIN_CMD` or
`MEMCACHED_PIN_CMD`; `{pid}`, `{cpus}`, and `{log}` are substituted and the
command is archived with the results.

The runner restarts and pre-fills the service for each trial, launches server-side
background workers only after pre-fill, drives the measured phase from the client, and records client output, `pidstat`, network
snapshots, scheduler traces, TMAS sysctls, kernel identity, and sched_ext state.
`service-trials.csv` and `service-summary.csv` contain throughput, p99 latency,
candidate/accepted/blocked decisions, decision-memory hits, and actual
migrations. Preserve the raw files for confidence intervals and exclusions.

For each sched_ext policy, run both `off` and `full`. A `full` run is accepted
only if the policy has a real TMAS adapter and decision tracepoint. Stock LAVD
or Pandemonium is a baseline, not “LAVD+TMAS.” Pin exact scx commits and command
line options in the activation commands.

## Recommended primary comparisons

1. Linux CFS without CAS: base versus base+TMAS.
2. Linux EEVDF with CAS disabled and enabled: each base versus base+TMAS.
3. `scx_lavd`: stock versus the TMAS adapter.
4. `scx_pandemonium`: stock versus the TMAS adapter.
5. Full TMAS versus `no-cache`, `no-fixed-cost`, `no-memory`, and the 1/3/5/10
   memory sensitivity points.

Do not compare raw latency across different schedulers as the only portability
claim. The defensible result is the paired delta from scheduler `S` to
`S+TMAS`, together with proposal volume, admission rate, and oracle errors.
