#!/usr/bin/env python3
import csv,os,statistics,sys
import matplotlib.pyplot as plt
root=sys.argv[1]; rows=list(csv.DictReader(open(os.path.join(root,"oracle-raw.csv"))))
fig,axs=plt.subplots(1,2,figsize=(7,2.8),sharey=True)
for ax,mode in zip(axs,["shared","private"]):
    subset=[r for r in rows if r["mode"]==mode]; loads=sorted({int(r["load"]) for r in subset})
    for placement,marker in [("src","o"),("dst","s"),("pair","^")]:
        ys=[]; es=[]
        for load in loads:
            vals=[int(r["iterations"])*1e9/int(r["elapsed_ns"]) for r in subset if int(r["load"])==load and r["placement"]==placement]
            ys.append(statistics.mean(vals)); es.append(statistics.stdev(vals) if len(vals)>1 else 0)
        ax.errorbar(loads,ys,yerr=es,marker=marker,capsize=2,label=placement)
    ax.set_title(mode); ax.set_xlabel("source load threads"); ax.grid(alpha=.25)
axs[0].set_ylabel("iterations/s"); axs[1].legend(frameon=False); fig.tight_layout(); fig.savefig(os.path.join(root,"oracle-throughput.pdf"),bbox_inches="tight"); fig.savefig(os.path.join(root,"oracle-throughput.png"),dpi=180,bbox_inches="tight")
