# TMAS supported-rule patch (Linux 7.3.6)

Apply `0004-tmas-supported-rule-7.3.6.patch` after
`0001-tmas-linux-7.3.6-eevdf-and-sched-ext.patch`:

```bash
git -C linux checkout v7.3.6
git -C linux apply /path/to/0001-tmas-linux-7.3.6-eevdf-and-sched-ext.patch
git -C linux apply /path/to/0004-tmas-supported-rule-7.3.6.patch
git -C linux apply /path/to/0005-tmas-skylakex-private-read-and-tracing-7.3.6.patch
git -C linux apply /path/to/0009-tmas-broadwell-x-private-read-7.3.6.patch
git -C linux apply /path/to/0010-tmas-wait-reduction-7.3.6.patch
```

The current `0005` includes the compact two-argument TMAS tracepoint. Patch
`0006-tmas-tracepoint-bpf-arg-limit-hotfix-7.3.6.patch` is only for a kernel
tree that already has the earlier, over-wide revision of `0005` applied.
For an older `0005` that rejects family 6 model 63, apply
`0007-tmas-haswell-x-private-read-hotfix-7.3.6.patch`; it is also unnecessary
with the current `0005`.

The admission rule becomes:

```text
src_wait = request_ns * competing_weight(src) / task_weight
dst_wait = request_ns * runnable_weight(dst) / task_weight
benefit = max(src_wait - dst_wait, 0)
private = estimated_private_cost_ns * private_weight_permille / 1000
coherence = 0                                      if src and dst share an LLC
          = estimated_coherence_cost_ns otherwise
cost = fixed_cost_ns + private + coherence + margin_ns
admit = benefit > cost
```

On same-LLC load balancing, patch `0010` applies that result after Linux's
hard migration checks and in place of the generic `task_hot()`/recency veto.
This distinction is essential: the earlier integration could block a Linux
migration but could not recover a beneficial migration that `task_hot()`
rejected. Cross-LLC moves retain Linux's NUMA and LLC-locality checks and are
outside the current evaluation scope.

The same binary also exposes a legacy-SCAM-compatible policy path:

```text
kernel.sched_tmas_policy=0   supported TMAS rule
kernel.sched_tmas_policy=1   legacy SCAM load-imbalance/coherence rule
```

Legacy mode uses CFS `load_avg`, converts fixed plus coherence cost into load
units using the task slice, and intentionally retains the same-LLC coherence
charge. This makes the baseline a runtime policy selection rather than a
different kernel build.

Patch 0005 changes the default private weight to 1000/1000. The earlier 0.30
value was derived while the kernel-side private-cost field was never populated,
so it is not valid evidence for damping. Fit the weight on a training run and
freeze it before the held-out evaluation.

The unexplained fixed 500-us benefit step is also removed. A zero
`sched_tmas_benefit_per_task_ns` selects the task's current EEVDF request size;
write a nonzero value only for an explicitly calibrated ablation.

Keep `fixed_cost_ns=5000` as a conservative placeholder until it is calibrated
from kernel migration traces.  Do not substitute `sched_setaffinity()` latency:
affinity is how the oracle benchmark forces a move, not an operation performed
by ordinary scheduler load balancing.  Also do not use the multi-millisecond
paired compute-control value as a fixed cost: it contains core activation,
frequency, queueing, and post-migration execution effects.

The Intel model-specific backend updates `tmas_private_cost_ns` from bounded
`L1D.REPLACEMENT` and `L2_RQSTS.DEMAND_DATA_RD_HIT` deltas at context switches.
The event-to-nanosecond costs and EWMA are runtime tunables and must be
calibrated. `tmas_coherence_cost_ns` remains a separate architecture backend.
Within one LLC, the coherence input
is deliberately ignored.  The coherence weight therefore defaults to zero;
cross-LLC use must remain disabled until a cross-LLC training and held-out
validation has calibrated that term.

This is an incremental research patch. Validate with `git apply --check` and a
kernel build against the server's exact 7.3.6 source/config before installation.
