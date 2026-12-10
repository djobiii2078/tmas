#!/usr/bin/env python3
"""Aggregate topology runs and score counter selectivity and predictive value."""
import csv, glob, math, os, statistics, sys
from collections import defaultdict

root, candidate = sys.argv[1:3]
positive = {"read-write", "write-write", "false-share"}
negative = {"private", "read-read", "stream"}
rows=[]
for perf_path in glob.glob(os.path.join(root,"*","data","perf-long.csv")):
    topology=os.path.basename(os.path.dirname(os.path.dirname(perf_path)))
    work={}
    for p in glob.glob(os.path.join(os.path.dirname(perf_path),"*.workload.csv")):
        rr=list(csv.DictReader(open(p,newline="")))
        if rr: work[os.path.basename(p).replace(".workload.csv","")]=rr[0]
    for r in csv.DictReader(open(perf_path,newline="")):
        try: count=float(r["count"].replace(",",""))
        except (ValueError,KeyError): continue
        tag=f"r{r['run']}-{r['mode']}-i{r['intensity']}"; w=work.get(tag,{})
        ops=int(w.get("ops0",0))+int(w.get("ops1",0)); ns=int(w.get("ns0",0))+int(w.get("ns1",0))
        rows.append(dict(topology=topology,run=r["run"],mode=r["mode"],intensity=r["intensity"],event=r["event"],
            count=count,count_per_op=count/ops if ops else float("nan"),count_per_ns=count/ns if ns else float("nan"),
            ns_per_op=float(w.get("ns_per_op","nan")),label=int(r["mode"] in positive) if r["mode"] in positive|negative else -1))

def corr(pairs):
    pairs=[p for p in pairs if all(math.isfinite(x) for x in p)]
    if len(pairs)<3:return float("nan")
    xs,ys=zip(*pairs); ax=statistics.fmean(xs); ay=statistics.fmean(ys)
    den=math.sqrt(sum((x-ax)**2 for x in xs)*sum((y-ay)**2 for y in ys))
    return sum((x-ax)*(y-ay) for x,y in pairs)/den if den else float("nan")
def auc(rr):
    pos=[x["count_per_op"] for x in rr if x["label"]==1]; neg=[x["count_per_op"] for x in rr if x["label"]==0]
    if not pos or not neg:return float("nan")
    return sum((p>n)+.5*(p==n) for p in pos for n in neg)/(len(pos)*len(neg))

fields=list(rows[0]) if rows else ["topology","run","mode","intensity","event","count","count_per_op","count_per_ns","ns_per_op","label"]
with open(os.path.join(root,"cache-signal-samples.csv"),"w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
summary=[]; groups=defaultdict(list)
for r in rows: groups[(r["topology"],r["event"])].append(r)
for (top,event),rr in sorted(groups.items()):
    summary.append(dict(topology=top,event=event,samples=len(rr),selectivity_auc=auc(rr),
        pearson_rate_vs_penalty=corr([(x["count_per_op"],x["ns_per_op"]) for x in rr])))
with open(os.path.join(root,"cache-signal-summary.csv"),"w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=["topology","event","samples","selectivity_auc","pearson_rate_vs_penalty"]); w.writeheader(); w.writerows(summary)
matched=[r for r in summary if r["event"]==candidate]
print(f"candidate={candidate}: {len(matched)} topology summaries; inspect cache-signal-summary.csv and do not accept a counter from correlation alone")
