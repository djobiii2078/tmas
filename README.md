# TMAS artifact

This folder contains the Linux 7.3.6 patches, workload sources, experiment
runners, analysis scripts, and plotting scripts used to evaluate TMAS (Thread
Migration Admission for Schedulers). It intentionally excludes raw results,
compiled binaries, paper sources, and machine-specific configuration.

The evaluated mechanism is scoped to migration between physical CPUs sharing
one last-level cache (LLC). TMAS admits or rejects a migration proposed by the
base scheduler; it does not select the task, destination, or balancing instant.

## Contents

| Path | Purpose |
|---|---|
| `kernel-patches/` | TMAS x86 Linux 7.3.6 series and stock-Linux research knobs |
| `kernel-patches/arm/` | Raspberry Pi Linux 6.18.58 ARM64 prototype patch |
| `experiments/osdi-final/` | Paper-facing experiment and processing entry points |
| `experiments/osdi-evaluation/` | Constructed oracle and Linux heuristic sweeps |
| `experiments/tmas-evaluation/` | Shared TMAS micro/service harness |
| `experiments/metric-tournament/` | PMU event validation and model selection |
| `experiments/motivation/` | C microbenchmarks built by the runners |
| `experiments/scheduler-evaluation/` | Trace parsing used by diagnostic replays |
| `config/lab.env.example` | Canonical site configuration template |
| `scripts/check_artifact.sh` | Static artifact validation |

The detailed experiment order and output schemas are documented in
`experiments/osdi-final/EXPERIMENT_RUNBOOK.md`.

## 1. Requirements

Server-side packages on Debian/Ubuntu:

```bash
sudo apt-get install build-essential python3 python3-venv trace-cmd \
  linux-perf stress-ng sysstat redis-server memcached numactl
```

Install the Python dependencies in a virtual environment:

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
```

For Redis and Memcached experiments, install `memtier_benchmark` on the client.
YCSB and GAPBS are optional and are required only when their corresponding
drivers are selected. The service runner executes on the server and connects
to the client through SSH.

## 2. Validate the package

```bash
make check
```

This performs shell and Python syntax checks, compiles every included C
workload in a temporary directory, verifies the patch series and required
support files, and rejects generated binaries or caches.

## 3. Build the TMAS kernel

Start from an unmodified Linux 7.3.6 source tree. Both a Git checkout and a
kernel.org release tree are supported.

```bash
export LINUX_SRC=/absolute/path/to/linux-7.3.6

make -C kernel-patches LINUX_SRC="$LINUX_SRC" check
make -C kernel-patches LINUX_SRC="$LINUX_SRC" apply
make -C kernel-patches LINUX_SRC="$LINUX_SRC" config
make -C kernel-patches LINUX_SRC="$LINUX_SRC" -j"$(nproc)" build
```

The TMAS series is applied in this order:

1. `0001-tmas-linux-7.3.6-eevdf-and-sched-ext.patch`
2. `0004-tmas-supported-rule-7.3.6.patch`
3. `0005-tmas-skylakex-private-read-and-tracing-7.3.6.patch`
4. `0009-tmas-broadwell-x-private-read-7.3.6.patch`
5. `0010-tmas-wait-reduction-7.3.6.patch`
6. `0008-sched-cache-nice-tries-override-7.3.6.patch`
7. `0002-linux-7.3.6-stock-migration-cost-sysctl.patch`

Patch `0009` adds Intel family 6/model 79 support. The PMU base patch also supports
models 63 and 85. After installing and booting the kernel, verify:

```bash
uname -r
grep -E 'CONFIG_SCHED_TMAS=|CONFIG_SCHED_TMAS_PMU_' \
  "/boot/config-$(uname -r)"
sudo dmesg | grep 'TMAS:'
cat /proc/sys/kernel/sched_tmas_pmu_ready_cpus
test -d /sys/kernel/debug/tracing/events/sched/sched_tmas_decision
```

The standalone stock-Linux motivation controls are
`0001-linux-7.3.6-stock-cache-nice-tries-override.patch` and
`0002-linux-7.3.6-stock-migration-cost-sysctl.patch`. Apply those to a separate,
clean Linux 7.3.6 tree when collecting Linux-only knob sweeps.

### ARM64 Raspberry Pi 5 kernel

The ARM prototype is derived from the public `Tchoutcha/scam_arm` repository
and uses `L1D_CACHE_INVAL` (`0x48`) as its cache-pressure signal. It targets the
exact Raspberry Pi `rpi-6.18.y` commit documented by that repository:

```bash
git clone --branch rpi-6.18.y \
  https://github.com/raspberrypi/linux.git linux-rpi
git -C linux-rpi checkout 7bc8e3ebb16d7287ad155d8d33c01c04dda1ee3d

make -C kernel-patches/arm LINUX_SRC="$PWD/linux-rpi" check
make -C kernel-patches/arm LINUX_SRC="$PWD/linux-rpi" apply config build
```

See `kernel-patches/arm/README.md` for provenance, configuration, verification,
and the original SCAM-named runtime controls retained by this prototype.

## 4. Configure the machine

```bash
cp config/lab.env.example config/lab.env
${EDITOR:-vi} config/lab.env
```

Set the kernel release check, server/client addresses, CPU lists, service
commands, YCSB paths, and optional GAPBS paths. Replace every calibration
placeholder before a paper-quality run. Do not copy SSH private keys into the
artifact; only record their local path through `CLIENT_SSH_KEY` or `--ssh-key`.

Check that `SRC`, `DST`, and `PEER` are distinct physical CPUs and that `SRC`
and `DST` share an LLC:

```bash
lscpu -e=CPU,CORE,SOCKET,NODE,CACHE,ONLINE
```

The examples below use CPUs 2, 4, and 6. Adjust them for the target machine.

## 5. Campaigns

Run all commands from `experiments/osdi-final` unless stated otherwise.

### Constructed stay/move oracle

```bash
sudo ../osdi-evaluation/run_constructed_oracle.sh \
  --config ../../config/lab.env --scheduler eevdf --cas on \
  --src 2 --dst 4 --peer 6 --stay-load-pair 2:0 --move-load-pair 2:0 \
  --stay-bytes 32768 --repetitions 30 \
  --output ../../results/final-constructed-oracle
```

### Linux recency and cache-nice sweep

Run this campaign on the stock Linux 7.3.6 knob kernel:

```bash
sudo ../osdi-evaluation/run_constructed_knob_sweep.sh \
  --config ../../config/lab.env --scheduler eevdf --cas on \
  --src 2 --dst 4 --peer 6 \
  --recency-ns default,0,50000,500000,2000000 \
  --cache-nice-tries default,0,1,2,4 \
  --repetitions 20 --measure-ms 250 \
  --output ../../results/final-linux-knobs
```

### Fixed migration handoff cost

```bash
sudo ../tmas-evaluation/run_migration_handoff.sh \
  --src 2 --dst 4 --controller 6 --repetitions 30 \
  --modes compute,private-read,private-write,stream \
  --sizes 65536,262144,1048576,4194304 \
  --output ../../results/final-handoff
```

### PMU metric selection

Select the event file matching the processor model:

```bash
sudo ./run_metric_validation.sh --src 2 --dst 4 --peer 6 \
  --event-file ../metric-tournament/events-x86-broadwellx.tsv \
  --sizes '16384 65536 262144 1048576 4194304 16777216' \
  --loads '0 1 2 4 6 8' --intensities '0 25 50 75 100' \
  --repetitions 20 --output ../../results/final-metrics
```

Freeze the selected events, coefficients, cache bounds, EWMA, fixed cost, and
decision-memory reuse boundary before running application experiments.

### Broader controlled opportunity matrix

```bash
sudo ./run_opportunity_oracle.sh --config ../../config/lab.env \
  --scheduler eevdf --cas on --src 2 --dst 4 --peer 6 \
  --hot-bytes 262144 \
  --load-pairs 0:0,1:0,0:1,2:1,1:2,4:2,2:4,4:4,8:7,7:8 \
  --repetitions 20 --oracle-margin-pct 1 \
  --output ../../results/final-opportunity
```

### Ablations

```bash
sudo ./run_private_read_ablation.sh --config ../../config/lab.env \
  --scheduler eevdf --cas on --src 2 --dst 4 --peer 6 \
  --repetitions 20 --output ../../results/final-ablation-private

sudo ./run_false_share_ablation.sh --config ../../config/lab.env \
  --scheduler eevdf --cas on --src 2 --dst 4 --peer 6 \
  --repetitions 20 --output ../../results/final-ablation-coherence
```

### Redis and Memcached

```bash
sudo ./run_application_matrix.sh --config ../../config/lab.env \
  --schedulers eevdf --cas on --profiles off,pin,full \
  --drivers memtier --clients 1,10,100 --pipelines 1,10,100 \
  --threads 4 --background-loads 0,28,50 \
  --seconds 10 --repetitions 10 --diagnostic-trace-repetitions 1 \
  --output ../../results/final-applications
```

Add `ycsb` to `--drivers` only after configuring the service-specific YCSB
installations. GAPBS is an optional local extension driven by the same wrapper.

### Overhead, phase changes, and fairness

```bash
sudo ./run_tmas_overhead.sh --config ../../config/lab.env \
  --src 2 --dst 4 --peer 6 --profiles off,observe,full \
  --modes compute,private-read --load-pairs 0:0,1:0,2:1,4:2,8:7 \
  --repetitions 30 --output ../../results/final-overhead

sudo ./run_phase_changes.sh --config ../../config/lab.env \
  --src 2 --dst 4 --peer 6 \
  --profiles off,no-memory,memory-1,memory-3,memory-5,memory-10 \
  --sequences private-read:compute,private-read:false-share \
  --load-pairs 2:0,4:2 --phases 20 --phase-ms 250 --window-ms 25 \
  --repetitions 20 --output ../../results/final-phase-changes

sudo ./run_fairness.sh --config ../../config/lab.env \
  --src 2 --dst 4 --peer 6 --profiles off,full \
  --modes compute,private-read --task-counts 2,4,8 \
  --seconds 5 --repetitions 20 --output ../../results/final-fairness
```

## 6. Process existing results

Processing does not require root:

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

Keep complete result directories. Aggregate CSVs alone cannot reconstruct
paired intervals, audit exclusions, change the oracle margin, or validate
diagnostic migration proposals.

## 7. Important interpretation rules

- Report `observe/off` as mechanism overhead. `full/off` also includes the
  performance effect of changed placement.
- The controlled forced stay/move experiments provide causal labels only for
  their constructed opportunities, not arbitrary application migrations.
- A PMU event must pass both individual and pinned-group preflight checks.
- Do not infer a cross-LLC coefficient from the same-LLC campaign.
- Report regressions and failed work-conservation cases; do not clip them to
  ties or discard them from aggregates.
