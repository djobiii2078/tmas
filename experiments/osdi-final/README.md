# Final OSDI experiment campaigns

The ordered paper execution checklist is in `EXPERIMENT_RUNBOOK.md`.

This directory is the paper-facing entry point for eight campaigns:

1. controlled one-second migration-opportunity oracle;
2. Redis, Memcached, and GAPBS across base schedulers and TMAS;
3. cumulative private-read and targeted false-sharing ablations;
4. PMU-event validation across cache and non-cache workload families;
5. tracing-disabled TMAS hot-path overhead;
6. decision-memory behavior under phase changes; and
7. fairness and work-conservation safety.

The paper and these controlled campaigns are deliberately scoped to migration
between CPUs sharing one last-level cache (LLC). The runners abort if `src` and
`dst` do not report the same LLC sharing set.

The scripts reuse the lower-level harnesses in `../tmas-evaluation` and
`../metric-tournament`. Raw traces and benchmark outputs are retained; analysis
never replaces them.

## Oracle semantics

A chosen action cannot be labeled from its own performance alone: the
counterfactual action was not observed. The controlled benchmark therefore
creates **one auditable migration opportunity per run**. It warms a fixed
working set on `src`, then executes the immediately following one-second
measurement under three matched placements:

- forced stay (the thread remains on `src`);
- forced move (a helper on `peer` requests migration to `dst` at the start of
  the window while the measured thread keeps executing); and
- policy placement (Linux or TMAS may use `src,dst`).

For each repetition and load pair, the faster forced placement is the oracle.
Differences within `--oracle-margin-pct` are marked indeterminate. A policy
move when stay wins is a harmful move; a policy stay when move wins is a missed
beneficial move. This supports causal good/bad-opportunity counts over repeated
controlled opportunities. It does **not** claim that an arbitrary candidate in
an application trace has a counterfactual label. If Linux migrates late during
the one-second window, the run is classified as a move and its lost work is
retained as regret; the data cannot attribute that delay to one unobserved
earlier rejection.

Reported throughput is always collected without tracing. A separate replay of
the policy placement supplies diagnostic proposal/admission traces; replay
counts are not used to compute performance or the oracle label.

The paper-facing campaign intentionally uses only `private-read` and
`false-share`, one fixed working-set size, and a balanced matrix of source and
destination loads.

## 1. Machine preparation

On the server install:

```bash
sudo apt-get install build-essential python3 python3-numpy python3-scipy \
  python3-sklearn python3-matplotlib trace-cmd stress-ng sysstat redis-server \
  memcached
```

Build GAPBS separately and generate the graph files used by the paper. Choose
the graph and GAPBS trial count so each command finishes normally in less than
ten seconds. The runner treats a timeout as a failed trial, not as a valid
partial result.

On the client install `memtier_benchmark`; install YCSB only if it is included
in `--drivers`. Verify passwordless SSH from the server to the client and allow
the Redis and Memcached ports through the experiment network.

Create the site configuration on the server:

```bash
cd experiments/osdi-final
cp ../tmas-evaluation/example.env my-lab.env
```

Set at least the following values in `my-lab.env`:

```bash
SERVER_ADDRESS='10.0.0.10'       # server address reachable by the client
CLIENT_SSH='bench-client'        # ssh host alias executed from the server
CLIENT_SSH_KEY='/home/Djob/.ssh/tmas_client_ed25519' # optional identity file
REDIS_START_CMD='redis-server --save "" --appendonly no --bind 0.0.0.0 --port 6379 --io-threads 15 --io-threads-do-reads yes'
MEMCACHED_START_CMD='memcached -m 8192 -t 13 -p 11211'
REDIS_PIN_CPUS='0,1,2,3,4,5,6,7,8,9,10,11,12,13'
REDIS_PIN_THREAD_REGEX='^io_thd_[0-9]+$'
REDIS_PIN_EXPECTED_THREADS=14
MEMCACHED_PIN_CPUS='0,1,2,3,4,5,6,7,8,9,10,11,12,13'
MEMCACHED_PIN_THREAD_REGEX='^(memcached|mc-worker)$'
MEMCACHED_PIN_EXPECTED_THREADS=14

BACKGROUND_CPU_COUNT=14
BACKGROUND_CPU_LIST='0-13'
BACKGROUND_CPU_METHOD='matrixprod'
BACKGROUND_LOAD_CMD='taskset -c {cpus} stress-ng --cpu {workers} --cpu-method {method}'

GAPBS_BFS_CMD='/opt/gapbs/bfs -f /data/kron16.sg -n 4'
GAPBS_PR_CMD='/opt/gapbs/pr -f /data/kron16.sg -i 10 -t 1e-4'
GAPBS_BFS_COMM='bfs'
GAPBS_PR_COMM='pr'
GAPBS_PIN_CPUS='0,1,2,3,4,5,6,7,8,9,10,11,12,13'
```

Those values reproduce the 14-core x86 placement described in the paper: 13
Memcached workers plus its orchestrator, and 14 Redis I/O helpers (Redis counts
its main thread in `--io-threads`, hence 15 creates 14 named helpers). For the
four-core Arm experiment use three Memcached workers plus the orchestrator,
Redis `--io-threads 5`, expected counts of four, and CPU lists `0,1,2,3`.

Keep the scheduler activation commands from `example.env`, but change their
kernel releases and sched_ext binary paths to the installed versions. CFS and
EEVDF normally require separate boots. A scheduler name supplied to a script
is only a label unless its activation command verifies or switches the actual
scheduler.

For `scx_lavd,full` and `scx_pandemonium,full`, the sched_ext policy must have
a real TMAS proposal adapter. Loading stock sched_ext while changing fair-class
TMAS sysctls does not create a valid “sched_ext + TMAS” configuration. Confirm
that `full_candidates` is nonzero in `application-comparison.csv`.

Before a full campaign, inspect topology and run dry checks:

```bash
lscpu -e=CPU,CORE,SOCKET,NODE,CACHE,ONLINE
sudo ./run_opportunity_oracle.sh --config ./my-lab.env \
  --src 2 --dst 4 --peer 6 --dry-run
sudo ./run_application_matrix.sh --config ./my-lab.env --dry-run
sudo ./run_metric_validation.sh --src 2 --dst 4 --peer 6 \
  --preflight-only --output ../../results/final-metric-preflight
```

## 2. Controlled Linux/TMAS opportunities

Run on the server booted into the TMAS EEVDF kernel:

```bash
sudo ./run_opportunity_oracle.sh \
  --config ./my-lab.env --scheduler eevdf --cas on \
  --src 2 --dst 4 --peer 6 --hot-bytes 262144 \
  --load-pairs 0:0,1:0,0:1,2:1,1:2,4:2,2:4,4:4,8:7,7:8 \
  --repetitions 20 --oracle-margin-pct 1 \
  --output ../../results/final-opportunity
```

Important outputs:

- `opportunity-trials.csv`: one causal label per controlled trial;
- `opportunity-summary.csv`: good moves, good stays, harmful moves, missed
  beneficial moves, accuracy, regret, and oracle efficiency;
- `opportunity-oracle.pdf`: paper-facing regret and incorrect-opportunity plot;
- `*.trace.txt` and `*.decisions.csv`: scheduler and TMAS evidence.

## 3. Private-read cumulative ablation

```bash
sudo ./run_private_read_ablation.sh \
  --config ./my-lab.env --scheduler eevdf --cas on \
  --src 2 --dst 4 --peer 6 --hot-bytes 262144 \
  --repetitions 20 --output ../../results/final-ablation
```

The configurations are ordered cumulatively:

1. full TMAS;
2. remove decision memory;
3. additionally remove the coherence term;
4. additionally remove all cache-pressure cost;
5. additionally remove fixed migration cost, leaving benefit-only admission.

`pin` and native `linux` are derived from the matched forced-stay and policy
runs of the `off` profile. Results are in `ablation-summary.csv` and
`private-read-ablation.pdf`.

## 4. PMU signal validation

On the Broadwell-X server, use the Broadwell-X event file after checking CPU
model 79. The runner aborts before collection if any required event or complete
PMU group is unavailable or multiplexed.

```bash
sudo ./run_metric_validation.sh --src 2 --dst 4 --peer 6 \
  --event-file ../metric-tournament/events-x86-broadwellx.tsv \
  --sizes '16384 65536 262144 1048576 4194304 16777216' \
  --loads '0 1 2 4 6 8' \
  --intensities '0 25 50 75 100' --repetitions 20 \
  --output ../../results/final-metrics
```

The workload matrix contains compute, private read/write, streaming,
read/read, read/write, write/write, and false sharing. The existing tournament
reports counter distributions and leave-one-family-out accuracy, balanced
accuracy, AUC, F1, TP/TN/FP/FN, harmful admissions, missed beneficial moves,
regret, coefficients, and deployment models. Do not select a signal from a
smoke run.

## 5. Redis, Memcached, and GAPBS

The command is launched on the server. Redis and Memcached load is generated
on `CLIENT_SSH`; GAPBS executes locally on the server. Each measured phase is
at most ten seconds. Service startup and dataset prefill are outside that
interval.

```bash
sudo ./run_application_matrix.sh --config ./my-lab.env \
  --schedulers eevdf --cas on \
  --ssh-key /home/Djob/.ssh/tmas_client_ed25519 \
  --profiles off,pin,full --drivers memtier \
  --clients 1,10,100 --pipelines 1,10,100 --threads 4 \
  --background-loads 0,28,50,71,100 \
  --seconds 10 --repetitions 10 \
  --diagnostic-trace-repetitions 1 \
  --output ../../results/final-applications
```

`--ssh-key` overrides `CLIENT_SSH_KEY` from the configuration. The harness
passes the key to `ssh` with `-i` and `IdentitiesOnly=yes`, validates that it
is readable before starting the matrix, records only its path in
`workload-config.txt`, and never copies the private key to the client.

For a YCSB campaign add `--drivers memtier,ycsb` and configure the client-side
YCSB variables from `../tmas-evaluation/example.env`. Use `YCSB_REDIS_BIN` and
`YCSB_MEMCACHED_BIN` (and, when needed, their corresponding
`*_WORKLOAD_FILE` variables) for distinct installations; `YCSB_BIN` remains
the shared fallback. The harness passes
`redis.host`/`redis.port` to the Redis binding and the required combined
`memcached.hosts=host:port` property to the Memcached binding. Pipeline values
apply only to memtier; YCSB is executed once per cell and recorded as pipeline
1.

Outputs:

- `services/service-trials.csv` and `services/service-summary.csv`;
- `gapbs/gapbs-trials.csv` and `gapbs/gapbs-summary.csv`;
- `application-comparison.csv`, which reports paired `full/off` throughput,
  p99-latency, and GAPBS-runtime ratios within each base scheduler.

Reported performance runs are trace-free. Diagnostic decision counts come
from a separate replay of the first repetition in each cell. Treat sched_ext
as an optional breadth experiment and use only a scheduler with a verified
TMAS proposal adapter.

The full command above is large. First validate one cell:

```bash
sudo ./run_application_matrix.sh --config ./my-lab.env \
  --schedulers eevdf --profiles off,pin,full --drivers memtier \
  --clients 1 --pipelines 1 --background-loads 0 \
  --seconds 3 --repetitions 1 \
  --output ../../results/final-applications-smoke
```

## 6. Hot-path overhead (tracing disabled)

This campaign separates the cost of PMU observation (`observe`) from the
end-to-end effect of enforcing admission (`full`). It uses software `perf`
events only, so it does not multiplex the hardware counters reserved by TMAS.
No tracepoint is enabled during the timed interval.

```bash
sudo ./run_tmas_overhead.sh --config ./my-lab.env \
  --src 2 --dst 4 --peer 6 --profiles off,observe,full \
  --modes compute,private-read \
  --load-pairs 0:0,1:0,2:1,4:2,8:7 --repetitions 30 \
  --output ../../results/final-overhead
```

Report `observe/off` as the mechanism overhead. Report `full/off` separately
as end-to-end performance because enforcement intentionally changes placement.

## 7. Phase-change safety of decision memory

The same target thread alternates every 250 ms; it is not restarted between
phases. Ten 25-ms windows expose transient loss after each change. The sweep
includes memory disabled and reuse lengths 1, 3, 5, and 10.

```bash
sudo ./run_phase_changes.sh --config ./my-lab.env \
  --src 2 --dst 4 --peer 6 \
  --profiles off,no-memory,memory-1,memory-3,memory-5,memory-10 \
  --sequences private-read:compute,private-read:false-share \
  --load-pairs 2:0,4:2 --phases 20 --phase-ms 250 --window-ms 25 \
  --repetitions 20 --output ../../results/final-phase-changes
```

Use `phase-summary.csv` to report the first-window/steady-state ratio, the
number of 25-ms windows to recover to 95% of steady state, and migrations per
phase. This is the safety argument for the selected reuse boundary, not a new
calibration knob. Timed repetitions run without tracing; one short diagnostic
trace per profile records `reuse_left` and the admission outcome. Pass
`--no-diagnostic-trace` only for an initial smoke run.

## 8. Fairness and work conservation

All workers warm on `src`, then become eligible on the same-LLC pair. This
creates an overloaded source and an available destination without introducing
cross-LLC effects.

```bash
sudo ./run_fairness.sh --config ./my-lab.env \
  --src 2 --dst 4 --peer 6 --profiles off,full \
  --modes compute,private-read --task-counts 2,4,8 \
  --seconds 5 --repetitions 20 \
  --output ../../results/final-fairness
```

The summary reports Jain's throughput index, minimum/mean worker throughput,
aggregate throughput, utilization of the two-CPU pair, and migrations. TMAS
should preserve utilization and fairness while changing which migrations are
admitted.

## 9. Reprocessing existing raw results

Analysis does not require root:

```bash
./process_results.sh \
  --oracle ../../results/final-opportunity \
  --ablation ../../results/final-ablation \
  --metrics ../../results/final-metrics \
  --applications ../../results/final-applications \
  --overhead ../../results/final-overhead \
  --phases ../../results/final-phase-changes \
  --fairness ../../results/final-fairness \
  --oracle-margin-pct 1
```

Preserve complete output directories. Aggregate CSV files alone cannot be used
to change the oracle margin, audit exclusions, recompute confidence intervals,
or verify that a sched_ext adapter actually produced proposals.
