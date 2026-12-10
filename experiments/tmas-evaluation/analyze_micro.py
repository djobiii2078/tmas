#!/usr/bin/env python3
"""Join forced-placement oracle trials with policy decisions and TMAS traces."""
import csv, math, os, statistics, sys
from collections import defaultdict

root = sys.argv[1]

def percentile(values, quantile):
    ordered = sorted(values)
    if not ordered: return float("nan")
    position = (len(ordered) - 1) * quantile
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper: return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction

def read_throughput(path):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return dict(throughput_ops_s=float("nan"), observed_migrations=0,
                    windows=0, initial_cpu=-1, final_cpu=-1,
                    first_migration_ns=-1, src_residency_ns=0,
                    dst_residency_ns=0, completion_ns=0, completed=0,
                    target_ops=0)
    last = max(rows, key=lambda row: int(row["elapsed_ns"]))
    end = int(last["elapsed_ns"])
    ops = int(last["total_ops"])
    completion_ns = int(last.get("completion_ns") or 0)
    completed = int(last.get("completed") or 1)
    target_ops = int(last.get("target_ops") or 0)
    timed_end = completion_ns if target_ops and completed and completion_ns else end
    result = dict(
        throughput_ops_s=ops * 1e9 / timed_end if timed_end else float("nan"),
        observed_migrations=int(last["migrations"]), windows=len(rows),
        initial_cpu=int(last.get("initial_cpu") or -1),
        final_cpu=int(last.get("cpu") or -1),
        first_migration_ns=int(last.get("first_migration_ns") or -1),
        src_residency_ns=int(last.get("src_residency_ns") or 0),
        dst_residency_ns=int(last.get("dst_residency_ns") or 0))
    result["completion_ns"] = completion_ns
    result["completed"] = completed
    result["target_ops"] = target_ops
    return result

def decision_counts(path):
    out = dict(candidates=0, blocked=0, accepted=0, memoized=0, actual_trace_migrations=0,
               pressure_sum=0, l1_replacements=0, l2_demand_hits=0,
               private_cost_sum=0, fixed_cost_sum=0, total_cost_sum=0,
               benefit_sum=0, src_wait_sum=0,
               dst_wait_sum=0, nonzero_private_samples=0)
    if not path or not os.path.exists(path):
        return out
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if r["kind"] == "migration": out["actual_trace_migrations"] += 1
            else:
                out["candidates"] += 1
                out["blocked"] += int(r["block"])
                out["memoized"] += int(r["memoized"])
                out["pressure_sum"] += int(r["pressure"])
                out["l1_replacements"] += int(r.get("l1_replacements") or 0)
                out["l2_demand_hits"] += int(r.get("l2_demand_hits") or 0)
                private_cost = int(r.get("private_cost") or r.get("cache_cost") or 0)
                out["private_cost_sum"] += private_cost
                out["fixed_cost_sum"] += int(r.get("fixed_cost") or 0)
                out["total_cost_sum"] += int(r.get("total_cost") or 0)
                out["benefit_sum"] += int(r.get("benefit") or 0)
                out["src_wait_sum"] += int(r.get("src_wait_ns") or 0)
                out["dst_wait_sum"] += int(r.get("dst_wait_ns") or 0)
                out["nonzero_private_samples"] += int(private_cost > 0)
    out["accepted"] = out["candidates"] - out["blocked"]
    return out

manifest = list(csv.DictReader(open(os.path.join(root, "manifest.csv"), newline="")))
for row in manifest:
    # Older result sets exposed only a source-side ``load`` dimension.
    row["src_load"] = row.get("src_load") or row.get("load") or "0"
    row["dst_load"] = row.get("dst_load") or "0"
trials = []
for r in manifest:
    measurement = read_throughput(os.path.join(root, r["result_csv"]))
    d = decision_counts(os.path.join(root, r["decision_csv"])) if r["decision_csv"] else decision_counts("")
    trials.append({**r, **measurement, **d})

# This table is useful even for a partial placement run.  The motivation-knob
# harness uses it to collect a shared stay/move reference and policy-only
# blocks without paying for three placements under every knob configuration.
placement_fields = list(trials[0]) if trials else list(manifest[0])
with open(os.path.join(root, "placement-trials.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=placement_fields)
    w.writeheader(); w.writerows(trials)

key_fields = ["scheduler", "cas", "tmas_profile", "rep", "mode",
              "src_load", "dst_load"]
cells = defaultdict(dict)
for r in trials:
    cells[tuple(r[k] for k in key_fields)][r["placement"]] = r

joined = []
for key, by_place in cells.items():
    if not all(p in by_place for p in ("stay", "move", "linux")): continue
    stay, move, policy = (by_place[p] for p in ("stay", "move", "linux"))
    oracle_move = int(move["throughput_ops_s"] > stay["throughput_ops_s"])
    policy_move = int(policy["observed_migrations"] > 0)
    oracle_tp = max(stay["throughput_ops_s"], move["throughput_ops_s"])
    joined.append({**{k:v for k,v in zip(key_fields,key)},
        # Retain the old field as a source-load alias for existing readers.
        "load": stay["src_load"],
        "stay_ops_s": stay["throughput_ops_s"], "move_ops_s": move["throughput_ops_s"],
        "policy_ops_s": policy["throughput_ops_s"], "oracle_action": "move" if oracle_move else "stay",
        "stay_completion_ns": stay["completion_ns"],
        "move_completion_ns": move["completion_ns"],
        "policy_completion_ns": policy["completion_ns"],
        "stay_completed": stay["completed"], "move_completed": move["completed"],
        "policy_completed": policy["completed"], "target_ops": policy["target_ops"],
        "policy_action": "move" if policy_move else "stay", "correct_action": int(oracle_move == policy_move),
        "harmful_move": int(policy_move and not oracle_move), "missed_move": int(oracle_move and not policy_move),
        "regret_pct": 100*(oracle_tp-policy["throughput_ops_s"])/oracle_tp if oracle_tp else float("nan"),
        "initial_cpu": policy["initial_cpu"], "final_cpu": policy["final_cpu"],
        "first_migration_ns": policy["first_migration_ns"],
        "src_residency_ns": policy["src_residency_ns"],
        "dst_residency_ns": policy["dst_residency_ns"],
        **{k: policy[k] for k in ("candidates","blocked","accepted","memoized","pressure_sum",
                                   "l1_replacements","l2_demand_hits","private_cost_sum",
                                   "fixed_cost_sum","total_cost_sum","benefit_sum",
                                   "src_wait_sum","dst_wait_sum",
                                   "nonzero_private_samples")},
        # This counter begins after the affinity opportunity, unlike the trace,
        # which also observes the benchmark's initial placement on src.
        "observed_migrations": policy["observed_migrations"],
        "actual_trace_migrations": policy["observed_migrations"]})

fields = list(joined[0]) if joined else key_fields
with open(os.path.join(root, "micro-trials.csv"), "w", newline="") as f:
    w=csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(joined)

summary=[]
groups=defaultdict(list)
for r in joined: groups[(r["scheduler"],r["cas"],r["tmas_profile"])].append(r)
for (sched,cas,profile), rr in sorted(groups.items()):
    def mean(k): return statistics.fmean(float(x[k]) for x in rr)
    completion = [int(x["policy_completion_ns"]) for x in rr
                  if int(x.get("target_ops") or 0) and int(x.get("policy_completed") or 0)]
    summary.append(dict(scheduler=sched,cas=cas,tmas_profile=profile,trials=len(rr),
        oracle_accuracy=mean("correct_action"),harmful_moves=sum(x["harmful_move"] for x in rr),
        missed_moves=sum(x["missed_move"] for x in rr),median_regret_pct=statistics.median(float(x["regret_pct"]) for x in rr),
        candidates=sum(int(x["candidates"]) for x in rr),accepted=sum(int(x["accepted"]) for x in rr),
        blocked=sum(int(x["blocked"]) for x in rr),memoized=sum(int(x["memoized"]) for x in rr),
        actual_migrations=sum(int(x["actual_trace_migrations"]) for x in rr),
        l1_replacements=sum(int(x["l1_replacements"]) for x in rr),
        l2_demand_hits=sum(int(x["l2_demand_hits"]) for x in rr),
        private_cost_sum=sum(int(x["private_cost_sum"]) for x in rr),
        fixed_cost_sum=sum(int(x["fixed_cost_sum"]) for x in rr),
        total_cost_sum=sum(int(x["total_cost_sum"]) for x in rr),
        benefit_sum=sum(int(x["benefit_sum"]) for x in rr),
        src_wait_sum=sum(int(x["src_wait_sum"]) for x in rr),
        dst_wait_sum=sum(int(x["dst_wait_sum"]) for x in rr),
        bounded_completed_trials=len(completion),
        mean_execution_ns=statistics.fmean(completion) if completion else float("nan"),
        median_execution_ns=statistics.median(completion) if completion else float("nan"),
        p95_execution_ns=percentile(completion, .95),
        p99_execution_ns=percentile(completion, .99),
        max_execution_ns=max(completion) if completion else float("nan"),
        mean_policy_throughput_ops_s=mean("policy_ops_s"),
        median_policy_throughput_ops_s=statistics.median(
            float(x["policy_ops_s"]) for x in rr),
        nonzero_private_samples=sum(int(x["nonzero_private_samples"]) for x in rr)))
sf=list(summary[0]) if summary else ["scheduler","cas","tmas_profile","trials"]
with open(os.path.join(root, "micro-summary.csv"), "w", newline="") as f:
    w=csv.DictWriter(f,fieldnames=sf); w.writeheader(); w.writerows(summary)
print(f"wrote {len(joined)} paired trials and {len(summary)} configuration summaries")
