# Supported-rule evaluation on Linux 7.3.6

## RQ1: what does the migration mechanism cost?

Use distinct physical cores; first run within one LLC and then across LLCs.
Do not select SMT siblings.

```bash
sudo ./run_migration_handoff.sh \
  --src 2 --dst 4 --controller 6 \
  --modes compute,private-read,private-write,stream \
  --sizes 65536,262144,1048576,4194304,16777216 \
  --warm-ms 1000 --post-ops 1000000 --repetitions 50 \
  --output results/handoff-same-llc
```

Repeat with a cross-LLC destination.  The two destination conditions mean:

- `keepalive=0`: destination may be idle/cold;
- `keepalive=1`: destination is activated, the helper exits, and the
  destination is idle immediately before the affinity request.

Report affinity-call time, request-to-first-destination execution, and post-work
time separately.  The signed return-to-first-destination value may be negative:
the worker can execute on the destination before the controller returns from
`pthread_setaffinity_np()`.  This is evidence that affinity-call duration and
migration handoff are related but not interchangeable quantities.

Affinity is used only to force the paired oracle move. To measure the normal
scheduler path, run the policy matrix—which records `sched_migrate_task` and
`sched_switch`—then calculate proposal-to-first-run latency:

```bash
python3 ./analyze_kernel_migration_latency.py results/admission-1048576/linux
```

This kernel-trace latency, rather than the affinity syscall time, is the
appropriate input when calibrating TMAS's fixed scheduler-migration term.

## RQ2: does the admission policy match the oracle?

Collect three policy phases on the same patched Linux 7.3.6 boot. The runner
disables the gate for Linux, selects the legacy compatibility equation for old
SCAM, and selects the supported equation for TMAS. Keep the governor,
turbo/C-state policy, CPU isolation, IRQ placement, and topology unchanged.

For every working-set size, run the following command in the corresponding
boot. `run_policy_phase.sh` refuses to label a legacy ABI as TMAS or vice versa.

### Phase A: Linux gate disabled

```bash
for size in 65536 262144 1048576 4194304 16777216; do
  sudo ./run_policy_phase.sh --policy linux --scheduler eevdf \
    --src 2 --dst 4 --peer 6 \
    --load-pairs 0:0,1:0,2:1,4:2,4:3,4:4,6:5,8:7 \
    --modes compute,private-read,private-write,stream,shared,false-share \
    --hot-bytes "$size" --warmup-ms 1000 --measure-ms 2000 \
    --repetitions 30 --output "results/admission-$size"
done
```

### Phase B: legacy SCAM compatibility policy

Run the same loop with `--policy old-scam`.

### Phase C: supported TMAS policy

Run the same loop with `--policy tmas`. Freeze the training-derived constants
before this boot; do not tune them from these results. Suggested exploratory
defaults are:

```bash
export TMAS_PRIVATE_WEIGHT_PERMILLE=1000
export TMAS_COHERENCE_WEIGHT_PERMILLE=0
export TMAS_FIXED_COST_NS=5000
export TMAS_MARGIN_NS=0
export TMAS_SAME_LLC_ZERO=1
export TMAS_BENEFIT_PER_TASK_NS=0
```

Before collecting the TMAS phase, require a live sampler and tracepoint:

```bash
test "$(cat /proc/sys/kernel/sched_tmas_pmu_ready_cpus)" -gt 0
test -d /sys/kernel/tracing/events/sched/sched_tmas_decision
```

`TMAS_BENEFIT_PER_TASK_NS=0` uses the task's EEVDF request size. Any nonzero
override is an ablation parameter and must be calibrated independently.

Each trial rotates forced stay, forced move, and policy placement. Forced
placements define the oracle only; the policy sees no post-outcome waiting
time. `policy-summary.csv` reports ordinary and balanced accuracy, precision,
recall, F1, harmful moves, missed beneficial moves, and regret. Use the `all`
rows for the primary result and workload rows to expose failure modes.

Each load pair is `source:destination`. The asymmetric progression moves from
an easy idle-destination case toward the admission boundary. For example,
`4:3` asks whether cache reconstruction is justified by only one runnable task
of load advantage. Keep these cells separate in the analysis rather than
collapsing them into source load alone.

## Primary comparisons

1. Linux versus oracle: current scheduler headroom.
2. Legacy SCAM versus oracle: coherence-only admission baseline.
3. Supported-rule TMAS versus oracle: deployable queue proxy plus damped private
   cost and same-LLC coherence gating.
4. TMAS versus Linux and SCAM: paired differences in balanced accuracy and
   regret, with bootstrap confidence intervals stratified by workload and load.

Do not present the prior approximately 90% offline result as the expected TMAS
accuracy. Treat it as an upper-bound result that used realized scheduler wait;
this experiment measures the accuracy of information available at decision
time.
