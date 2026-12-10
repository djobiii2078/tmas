#!/usr/bin/env python3
import csv,os,statistics,sys
import matplotlib.pyplot as plt
root=sys.argv[1]; rows=list(csv.DictReader(open(os.path.join(root,"decision-summary.csv"))))
configs=[]
for r in rows:
    if r["config"] not in configs: configs.append(r["config"])
metrics=[("migrations","Actual migrations"),("blocked","Blocked candidates"),("memoized","Memoized decisions")]
fig,axs=plt.subplots(1,3,figsize=(9,2.8))
for ax,(key,label) in zip(axs,metrics):
    vals=[[int(r[key]) for r in rows if r["config"]==c] for c in configs]
    means=[statistics.mean(v) if v else 0 for v in vals]; errs=[statistics.stdev(v) if len(v)>1 else 0 for v in vals]
    ax.bar(range(len(configs)),means,yerr=errs,capsize=2); ax.set_title(label); ax.set_xticks(range(len(configs)),configs,rotation=55,ha="right"); ax.grid(axis="y",alpha=.25)
fig.tight_layout(); fig.savefig(os.path.join(root,"scheduler-ablation.pdf"),bbox_inches="tight"); fig.savefig(os.path.join(root,"scheduler-ablation.png"),dpi=180,bbox_inches="tight")
