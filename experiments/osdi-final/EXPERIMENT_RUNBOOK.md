# TMAS OSDI experiment runbook

This is the canonical execution order for the same-LLC paper. Commands assume
the server is in `experiments/osdi-final`, `my-lab.env` contains the frozen
machine-specific constants, SMT is disabled, frequency and interrupt settings
are fixed, and CPUs 2, 4, and 6 are distinct physical CPUs in one LLC.

Do not run all campaigns from one shell script. Counter selection and fixed
cost calibration must finish before the TMAS kernel is built, and CFS/EEVDF or
sched_ext comparisons can require different boots.

## 0. Preflight and provenance

Goal: reject the wrong kernel, wrong PMU encodings, unavailable counters,
multiplexing, or a cross-LLC CPU selection before collecting results.

```bash
lscpu -e=CPU,CORE,SOCKET,NODE,CACHE,ONLINE
sudo ./run_metric_validation.sh --src 2 --dst 4 --peer 6 \
  --event-file ../metric-tournament/events-x86-broadwellx.tsv \
  --preflight-only --output ../../results/final-metric-preflight
sudo ./run_opportunity_oracle.sh --config ./my-lab.env \
  --src 2 --dst 4 --peer 6 --dry-run
sudo ./run_application_matrix.sh --config ./my-lab.env --dry-run
```

Retain `lscpu`, `/proc/cpuinfo`, kernel config, command line, governor,
mitigation state, IRQ placement, and every `meta-*` directory.

## 1. Constructed decision oracle

Goal: count how often pinning, native Linux, and full TMAS miss two actions
that are fixed before collection: retain a warmed private-L1 dependent-read
phase, and move a register-only 2x2 matrix phase to a less-loaded CPU. Forced
placements validate the construction but never define the labels.

```bash
sudo ../osdi-evaluation/run_constructed_oracle.sh \
  --config ./my-lab.env --scheduler eevdf --cas on \
  --src 2 --dst 4 --peer 6 \
  --stay-load-pair 2:0 --move-load-pair 2:0 \
  --stay-bytes 32768 --warmup-ms 100 --measure-ms 20 \
  --decision-horizon-ms 10 --repetitions 30 \
  --output ../../results/final-constructed-oracle
```

Do not report a scenario unless `constructed-oracle-validation.csv` records
`construction_valid=1`.

## 2. Linux motivation and global-knob sweep

Goal: answer whether global migration recency and cache-nice retry heuristics
can simultaneously avoid harmful moves and missed beneficial moves across
workloads and balanced load directions. The default/default cell also
generates the introduction's pin-versus-unpinned plot.

Script: `../osdi-evaluation/run_motivation_knobs.sh`.

```bash
sudo ../osdi-evaluation/run_motivation_knobs.sh \
  --config ./my-lab.env --scheduler eevdf --cas on \
  --src 2 --dst 4 --peer 6 \
  --recency-ns default,0,50000,500000,2000000 \
  --modes compute,private-read,private-write,stream,shared,false-share \
  --load-pairs 0:0,1:0,0:1,4:2,2:4,4:4,8:7,7:8 \
  --repetitions 20 --oracle-margin-pct 1 \
  --decision-horizon-ms 1000 --compare-tmas \
  --output ../../results/final-linux-knobs
```

Add the research-only retry sweep only when the kernel exports its override:

```bash
  --cache-nice-path /proc/sys/kernel/sched_cache_nice_tries_override \
  --cache-nice-tries default,0,1,2,4,8
```

Primary outputs: `linux-knob-summary.csv`, `linux-knob-trials.csv`,
`policy-summary.csv`, `default-linux-vs-tmas.csv`,
`linux-vs-tmas-deltas.csv`, `linux-vs-tmas-paired-summary.csv`,
`introduction-default-summary.csv`, and the
motivation figures. The v2 protocol uses one frozen median oracle across
randomized repetitions and records first-migration time without tracing.
Moves after the declared horizon are late, not timely admissions. Select a
global setting on a tuning split and report it on disjoint repetitions or
workload families.

## 3. Kernel handoff cost

Goal: bound the fixed handoff cost without charging the measured target for
issuing an affinity syscall. A controller CPU requests the handoff while the
target keeps executing. This is a controlled kernel-handoff proxy; do not call
it a naturally selected load-balancer migration.

Script: `../tmas-evaluation/run_migration_handoff.sh`.

```bash
sudo ../tmas-evaluation/run_migration_handoff.sh \
  --src 2 --dst 4 --controller 6 --repetitions 30 \
  --modes compute,private-read,private-write,stream \
  --sizes 65536,262144,1048576,4194304 \
  --output ../../results/final-handoff
```

Primary outputs: `handoff-summary.csv` and `cfixed-handoff-ns.txt`. Use the
compute control for `C_fixed`; private/stream rows characterize additional
cache recovery, not fixed scheduler work.

## 4. PMU signal selection and coefficient fitting

Goal: select task-attached PMU signals, normalizers, and non-negative cost
coefficients using workload-family holdout; test incremental value beyond
fixed cost and queueing benefit; validate a non-cache-sensitive control.

Script: `run_metric_validation.sh`.

```bash
sudo ./run_metric_validation.sh --src 2 --dst 4 --peer 6 \
  --event-file ../metric-tournament/events-x86-broadwellx.tsv \
  --sizes '16384 65536 262144 1048576 4194304 16777216' \
  --loads '0 1 2 4 6 8' --intensities '0 25 50 75 100' \
  --repetitions 20 --output ../../results/final-metrics
```

Primary outputs: `event-preflight.csv`, `physical-model-summary.csv`,
`classification-report.csv`, `control-validation.csv`,
`model-coefficients.csv`, `model-normalizers.csv`, and
`deployment-models.csv`. Freeze the selected model before application runs.
Because this paper is same-LLC only, do not claim a cross-LLC coefficient from
this campaign. Same-LLC coherence can still be nonzero and must be decided by
the held-out false/true-sharing results rather than topology alone.

## 5. Freeze and build checkpoint

Goal: prevent application-specific tuning. Record the chosen events, raw
encodings, cache bounds, EWMA, alpha, same-LLC coherence coefficient,
`C_fixed`, and decision-memory boundary. Rebuild and boot one frozen kernel.

Required checks:

```bash
uname -r
sudo dmesg | grep 'TMAS:'
cat /proc/sys/kernel/sched_tmas_pmu_ready_cpus
grep -E 'CONFIG_SCHED_TMAS=|CONFIG_SCHED_TMAS_PMU_' /boot/config-"$(uname -r)"
```

There is deliberately no script that automatically chooses the winning model:
that scientific choice must be registered from the held-out results.

## 6. Broader controlled decision generalization

Goal: compare native Linux and full TMAS against causal forced-stay/forced-move
replays for private reads and false sharing. Report harmful moves, missed
beneficial moves, accuracy, regret, and oracle-normalized throughput.

Script: `run_opportunity_oracle.sh`.

```bash
sudo ./run_opportunity_oracle.sh --config ./my-lab.env \
  --scheduler eevdf --cas on --src 2 --dst 4 --peer 6 \
  --hot-bytes 262144 \
  --load-pairs 0:0,1:0,0:1,2:1,1:2,4:2,2:4,4:4,8:7,7:8 \
  --repetitions 20 --oracle-margin-pct 1 \
  --output ../../results/final-opportunity
```

The forced move is requested asynchronously by the helper CPU. All reported
throughput is trace-free; a separate replay supplies diagnostic trace rows.
Primary outputs: `opportunity-trials.csv`, `opportunity-summary.csv`, and
`opportunity-oracle.pdf`.

## 7. Mechanism ablations

Goal A: cumulative private-read ablation of decision memory, private cache
cost, fixed cost, and benefit-only admission.

```bash
sudo ./run_private_read_ablation.sh --config ./my-lab.env \
  --scheduler eevdf --cas on --src 2 --dst 4 --peer 6 \
  --repetitions 20 --output ../../results/final-ablation-private
```

Goal B: isolate the same-LLC coherence term on a workload that actually
produces false sharing. A private-read-only campaign cannot validate this term.

```bash
sudo ./run_false_share_ablation.sh --config ./my-lab.env \
  --scheduler eevdf --cas on --src 2 --dst 4 --peer 6 \
  --repetitions 20 --output ../../results/final-ablation-coherence
```

Primary outputs: `ablation-trials.csv` and `ablation-summary.csv` in each
directory.

## 8. Redis, Memcached, YCSB, and GAPBS

Goal: validate end-to-end throughput, tail latency, and graph-kernel runtime
under 0/28/50/71/100% background load using the frozen model.

Script: `run_application_matrix.sh`.

```bash
sudo ./run_application_matrix.sh --config ./my-lab.env \
  --schedulers eevdf --cas on --profiles off,pin,full \
  --drivers memtier,ycsb --clients 1,10,100 --pipelines 1,10,100 \
  --threads 4 --background-loads 0,28,50,71,100 \
  --seconds 10 --repetitions 10 \
  --diagnostic-trace-repetitions 1 \
  --output ../../results/final-applications
```

The pipeline sweep applies to memtier only. YCSB uses a thread-count sweep and
is run once per cell with `pipeline=1`; the harness does not duplicate YCSB
trials for the memtier pipeline values.

Reported performance runs are trace-free. Only the first repetition of each
cell is replayed with tracing for proposal/admission diagnostics. Primary
outputs: `services/service-trials.csv`, `services/service-summary.csv`,
`gapbs/gapbs-trials.csv`, `gapbs/gapbs-summary.csv`, and
`application-comparison.csv` with paired ratios and bootstrap intervals.

The `pin` profile reproduces the application-specific baseline: Memcached's 13
workers and orchestrator are mapped one-to-one to 14 physical CPUs; Redis's 14
I/O helper threads are mapped one-to-one while its command and background
threads remain unpinned; and every GAPBS OpenMP thread is bound through explicit
OpenMP places. Every effective service `taskset` command is saved in a
`*.placement.txt` file, while GAPBS records its OpenMP placement environment.
Redis counts the main thread in `--io-threads`, so the 14-helper x86 setup uses
`--io-threads 15`; the four-helper Arm setup uses `--io-threads 5`.

The current service and GAPBS runners execute complete profile blocks. For the
paper-quality campaign, either change them to alternate `off` and `full` within
each matched cell or run two complete campaigns with reversed profile order and
combine paired repetitions. Do not rely on a single blocked-order campaign when
claiming small differences, because temperature and background drift can be of
the same magnitude.

## 8. Hot-path and resource overhead

Goal: separate observation overhead (`observe/off`) from end-to-end policy
effect (`full/off`) with tracing disabled. Report throughput, software perf
events, CPU migrations, and RAPL energy when exposed.

```bash
sudo ./run_tmas_overhead.sh --config ./my-lab.env \
  --src 2 --dst 4 --peer 6 --profiles off,observe,full \
  --modes compute,private-read --load-pairs 0:0,1:0,2:1,4:2,8:7 \
  --repetitions 30 --output ../../results/final-overhead
```

To measure static per-task memory growth, compare matching unstripped builds:

```bash
./compare_task_struct_size.sh \
  --baseline-vmlinux /path/to/stock/vmlinux \
  --tmas-vmlinux /path/to/tmas/vmlinux \
  > ../../results/final-overhead/task-struct-size.txt
```

Primary output: `overhead-summary.csv`. Do not describe `full/off` as pure
mechanism overhead because enforcement intentionally changes placement.

## 9. Decision memory under phase changes

Goal: determine whether reuse length preserves savings without carrying a
stale decision across compute/private/coherence phase boundaries.

```bash
sudo ./run_phase_changes.sh --config ./my-lab.env \
  --src 2 --dst 4 --peer 6 \
  --profiles off,no-memory,memory-1,memory-3,memory-5,memory-10 \
  --sequences private-read:compute,private-read:false-share \
  --load-pairs 2:0,4:2 --phases 20 --phase-ms 250 --window-ms 25 \
  --repetitions 20 --output ../../results/final-phase-changes
```

Primary outputs: `phase-transitions.csv`, `phase-summary.csv`, and separate
`diagnostic-*.decisions.csv` traces. Report first-window/steady-state ratio and
windows to 95% recovery.

## 10. Fairness and work conservation

Goal: ensure that admission does not strand runnable work on an overloaded
source or distort per-thread CPU shares. Workers warm on the source and then
become eligible on the two-CPU same-LLC pair.

```bash
sudo ./run_fairness.sh --config ./my-lab.env \
  --src 2 --dst 4 --peer 6 --profiles off,full \
  --modes compute,private-read --task-counts 2,4,8 \
  --seconds 5 --repetitions 20 --output ../../results/final-fairness
```

Primary outputs: `fairness-runs.csv` and `fairness-summary.csv`, including
Jain's index, minimum/mean throughput, pair utilization, total throughput, and
migrations.

## 11. Arm protocol transfer

Goal: demonstrate that the event-selection protocol transfers, not that x86
event names transfer. On the Raspberry Pi 5/Cortex-A76, validate
`L1D_CACHE_INVAL`, including cache-maintenance negative controls, before
running the Arm policy/application matrix.

```bash
sudo ../osdi-evaluation/run_osdi_arm.sh signal \
  --event-file ../metric-tournament/events-arm-cortex-a76.tsv \
  --src 0 --dst 1 --peer 2 --output ../../results/final-arm
sudo ../osdi-evaluation/run_osdi_arm.sh policy --config ./my-arm.env \
  --event-file ../metric-tournament/events-arm-cortex-a76.tsv \
  --src 0 --dst 1 --peer 2 --output ../../results/final-arm
```

Current limitation: the wrapper contains the core candidate events, whereas
the existing paper text describes a wider 14-event/2160-run campaign. Use the
original raw Arm campaign for those claims, or extend the TSV and archive the
full raw output before claiming that exact protocol.

## 12. Optional sched_ext breadth

Goal: show generality across a materially different scheduler, not improve the
main Linux comparison. Use only `scx_lavd`, and only if a real adapter exposes
source, destination, and benefit proposals to TMAS.

```bash
sudo ./run_application_matrix.sh --config ./my-lab.env \
  --schedulers scx_lavd --cas unchanged --profiles off,full \
  --drivers memtier --clients 1,10,100 --pipelines 1,10,100 \
  --background-loads 0,28,50,71,100 --seconds 10 --repetitions 10 \
  --output ../../results/final-applications-lavd
```

If `full_candidates` is zero, the adapter is not active and `scx_lavd+TMAS`
must not be reported. Pandemonium is not required for the paper.

## Reprocessing

```bash
./process_results.sh \
  --oracle ../../results/final-opportunity \
  --ablation ../../results/final-ablation-private \
  --metrics ../../results/final-metrics \
  --applications ../../results/final-applications \
  --overhead ../../results/final-overhead \
  --phases ../../results/final-phase-changes \
  --fairness ../../results/final-fairness \
  --oracle-margin-pct 1
```

The false-sharing ablation is reprocessed separately with
`analyze_ablation.py`. Preserve complete raw directories; aggregate CSV files
cannot reconstruct paired intervals, exclusions, or adapter validity.

## Claims that must match the final data

Before freezing the paper, reconcile these draft/harness mismatches:

- restrict the PMU placement text to same-LLC CPUs; the current draft still
  describes SMT, cross-LLC, and NUMA placement sweeps;
- call `cfixed-handoff-ns.txt` a controlled kernel-handoff proxy, not a sample
  of naturally selected load-balancer migrations;
- remove the Nginx, RocksDB, and PostgreSQL result claims unless their raw
  repetitions and reproducible launch scripts are restored;
- verify that every `pin` trial has a nonempty placement log; the runner aborts
  if the expected Redis or Memcached thread count does not match the CPU list;
- keep sched_ext optional unless a real scheduler-specific proposal adapter is
  present and produces nonzero candidates; and
- replace the placeholder `TMAS_COHERENCE_WEIGHT_PERMILLE=0` and
  `TMAS_SAME_LLC_ZERO=1` values in `my-lab.env` with the frozen held-out model.
  Same-LLC placement does not by itself prove that coherence cost is zero.
