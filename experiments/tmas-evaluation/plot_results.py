#!/usr/bin/env python3
"""Create paper-review plots from TMAS aggregate CSVs (raw files stay intact)."""
import csv, os, sys
import matplotlib.pyplot as plt

root=sys.argv[1]
def rows(name):
    path=os.path.join(root,name)
    return list(csv.DictReader(open(path,newline=""))) if os.path.exists(path) else []

micro=rows("micro-summary.csv")
signal=rows("cache-signal-summary.csv")
service=rows("service-summary.csv")
performance=rows("policy-performance-comparison.csv")
if micro:
    labels=[f"{r['scheduler']}\n{r['tmas_profile']}" for r in micro]
    fig,ax=plt.subplots(1,2,figsize=(max(7,len(labels)*.75),3.2),layout="constrained")
    ax[0].bar(range(len(micro)),[100*float(r["oracle_accuracy"]) for r in micro],color="#2878b5")
    ax[0].set(ylabel="Oracle agreement (%)",ylim=(0,100)); ax[0].set_xticks(range(len(labels)),labels,rotation=35,ha="right")
    harmful=[int(r["harmful_moves"]) for r in micro]; missed=[int(r["missed_moves"]) for r in micro]
    ax[1].bar(range(len(micro)),harmful,label="harmful move",color="#d9534f")
    ax[1].bar(range(len(micro)),missed,bottom=harmful,label="missed move",color="#f0ad4e")
    ax[1].set(ylabel="Oracle errors"); ax[1].set_xticks(range(len(labels)),labels,rotation=35,ha="right"); ax[1].legend(frameon=False)
    for ext in ("pdf","png"): fig.savefig(os.path.join(root,f"micro-summary.{ext}"),dpi=220)
    plt.close(fig)
if signal:
    labels=[f"{r['topology']}\n{r['event']}" for r in signal]
    fig,ax=plt.subplots(figsize=(max(7,len(labels)*.6),3.2),layout="constrained")
    ax.bar(range(len(signal)),[float(r["selectivity_auc"]) for r in signal],color="#2a9d8f")
    ax.axhline(.5,color="black",lw=.8,ls="--"); ax.set(ylabel="Coherence selectivity AUC",ylim=(0,1))
    ax.set_xticks(range(len(labels)),labels,rotation=40,ha="right")
    for ext in ("pdf","png"): fig.savefig(os.path.join(root,f"cache-signal-summary.{ext}"),dpi=220)
    plt.close(fig)
if service:
    # Normalize within identical workload/scheduler cells to the TMAS-off row.
    key=lambda r:(r["scheduler"],r["cas"],r["service"],r["driver"],r["clients"],r["threads"],r["pipeline"],r["background_workers"])
    base={key(r):r for r in service if r["tmas_profile"]=="off"}
    plotted=[]
    skipped=[]
    for r in service:
        b=base.get(key(r))
        if not b or not r["median_throughput_ops_s"] or not b["median_throughput_ops_s"]:continue
        candidate=float(r["median_throughput_ops_s"]); baseline=float(b["median_throughput_ops_s"])
        if candidate <= 0 or baseline <= 0:
            skipped.append((key(r),candidate,baseline)); continue
        plotted.append((f"{r['scheduler']}\n{r['service']}\n{r['tmas_profile']}",candidate/baseline))
    if skipped:
        print(f"warning: omitted {len(skipped)} service rows with non-positive candidate/baseline throughput",file=sys.stderr)
    if plotted:
        fig,ax=plt.subplots(figsize=(max(7,len(plotted)*.55),3.2),layout="constrained")
        ax.bar(range(len(plotted)),[x[1] for x in plotted],color="#2878b5"); ax.axhline(1,color="black",lw=.8)
        ax.set(ylabel="Throughput / scheduler baseline"); ax.set_xticks(range(len(plotted)),[x[0] for x in plotted],rotation=40,ha="right")
        for ext in ("pdf","png"): fig.savefig(os.path.join(root,f"service-throughput-normalized.{ext}"),dpi=220)
        plt.close(fig)
if performance:
    selected=[r for r in performance if r["scope"]=="mode"]
    if selected:
        labels=[f"{r['candidate_policy']}\n{r['mode']}" for r in selected]
        x=range(len(selected))
        fig,ax=plt.subplots(1,2,figsize=(max(8,len(selected)*.72),3.4),layout="constrained")
        colors=["#D55E00" if r["candidate_policy"]=="old-scam" else "#0072B2" for r in selected]
        policy_delta=[float(r["policy_throughput_delta_pct"]) for r in selected]
        oracle_delta=[float(r["oracle_throughput_delta_pct"]) for r in selected]
        efficiency_delta=[float(r["oracle_efficiency_delta_pp"]) for r in selected]
        ax[0].bar(x,policy_delta,color=colors,label="measured policy")
        ax[0].scatter(x,oracle_delta,color="black",marker="D",s=18,zorder=3,label="forced-oracle drift")
        ax[0].axhline(0,color="black",lw=.8)
        ax[0].set(ylabel="Throughput vs. Linux (%)")
        ax[0].set_xticks(list(x),labels,rotation=35,ha="right")
        ax[0].legend(frameon=False,fontsize=8)
        ax[1].bar(x,efficiency_delta,color=colors)
        ax[1].axhline(0,color="black",lw=.8)
        ax[1].set(ylabel="Oracle efficiency delta (pp)")
        ax[1].set_xticks(list(x),labels,rotation=35,ha="right")
        for ext in ("pdf","png"):
            fig.savefig(os.path.join(root,f"policy-performance-comparison.{ext}"),dpi=220)
        plt.close(fig)
if not (micro or signal or service or performance):
    raise SystemExit("no recognized summary CSV in result directory")
