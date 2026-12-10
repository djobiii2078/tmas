#!/usr/bin/env python3
"""Extract common memtier/YCSB metrics and join TMAS decision counts."""
import csv, json, os, re, statistics, sys
from collections import defaultdict
root=sys.argv[1]

def recursive_values(obj, prefix=""):
    if isinstance(obj,dict):
        for k,v in obj.items(): yield from recursive_values(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(obj,list):
        for i,v in enumerate(obj): yield from recursive_values(v, f"{prefix}[{i}]")
    else: yield prefix,obj

def parse_client(path,driver):
    text=open(path,errors="replace").read(); metrics={"throughput_ops_s":"","p50_us":"","p95_us":"","p99_us":""}
    if driver=="memtier":
        try:
            start=text.find("{"); obj=json.loads(text[start:]); vals=list(recursive_values(obj))
            throughput_candidates=[]
            for key,value in vals:
                norm=key.lower().replace(" ","").replace("_","")
                try: val=float(value)
                except (TypeError,ValueError): continue
                if "ops/sec" in key.lower() or norm.endswith("opssec"):
                    # memtier reports Ops/sec for Sets, Gets, Waits, and
                    # Totals. Keeping the last recursive value can turn a
                    # healthy run into zero when a zero-op command is last.
                    # Prefer the aggregate Totals object explicitly.
                    score=2 if "totals" in norm else 1
                    throughput_candidates.append((score,val,key))
                if "p99" in norm and ("lat" in norm or "percentile" in norm): metrics["p99_us"]=val
                elif "p95" in norm and ("lat" in norm or "percentile" in norm): metrics["p95_us"]=val
                elif "p50" in norm and ("lat" in norm or "percentile" in norm): metrics["p50_us"]=val
            if throughput_candidates:
                metrics["throughput_ops_s"]=max(throughput_candidates,key=lambda item:item[0])[1]
        except (json.JSONDecodeError,ValueError):
            m=re.search(r"Totals\s+([\d.]+)\s+.*?([\d.]+)\s*$",text,re.M); metrics["throughput_ops_s"]=float(m.group(1)) if m else ""
    else:
        patterns={"throughput_ops_s":r"\[OVERALL\], Throughput\(ops/sec\), ([\d.]+)",
                  "p95_us":r"\[(?:READ|UPDATE)\], 95thPercentileLatency\(us\), ([\d.]+)",
                  "p99_us":r"\[(?:READ|UPDATE)\], 99thPercentileLatency\(us\), ([\d.]+)"}
        for k,p in patterns.items():
            vals=[float(x) for x in re.findall(p,text)]; metrics[k]=max(vals) if vals else ""
    return metrics

def decisions(path):
    out=dict(candidates=0,accepted=0,blocked=0,memoized=0,actual_migrations=0)
    if not path or not os.path.isfile(path): return out
    for r in csv.DictReader(open(path,newline="")):
        if r["kind"]=="migration":out["actual_migrations"]+=1
        else: out["candidates"]+=1; out["blocked"]+=int(r["block"]); out["memoized"]+=int(r["memoized"])
    out["accepted"]=out["candidates"]-out["blocked"]; return out

rows=[]
for r in csv.DictReader(open(os.path.join(root,"manifest.csv"),newline="")):
    metrics=parse_client(os.path.join(root,r["client_output"]),r["driver"])
    try: throughput=float(metrics["throughput_ops_s"])
    except (TypeError,ValueError): throughput=None
    valid=throughput is not None and throughput>0
    reason="" if valid else ("missing throughput" if throughput is None else "non-positive throughput")
    rows.append({**r,**metrics,"valid_trial":int(valid),"invalid_reason":reason,
                 **decisions(os.path.join(root,r["decision_csv"]))})
fields=list(rows[0]) if rows else []
with open(os.path.join(root,"service-trials.csv"),"w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
keys=["scheduler","cas","tmas_profile","service","driver","clients","threads","pipeline","background_load_pct","background_workers","background_workload"]
groups=defaultdict(list)
for r in rows:groups[tuple(r[k] for k in keys)].append(r)
summary=[]
for key,rr in sorted(groups.items()):
    def med(name):
        x=[float(r[name]) for r in rr if r["valid_trial"] and r[name] != ""]; return statistics.median(x) if x else ""
    summary.append({**dict(zip(keys,key)),"trials":len(rr),
        "valid_trials":sum(int(r["valid_trial"]) for r in rr),
        "invalid_trials":sum(not int(r["valid_trial"]) for r in rr),
        "median_throughput_ops_s":med("throughput_ops_s"),"median_p99_us":med("p99_us"),
        "candidates":sum(int(r["candidates"]) for r in rr),"accepted":sum(int(r["accepted"]) for r in rr),"blocked":sum(int(r["blocked"]) for r in rr),
        "memoized":sum(int(r["memoized"]) for r in rr),"actual_migrations":sum(int(r["actual_migrations"]) for r in rr)})
sf=list(summary[0]) if summary else keys
with open(os.path.join(root,"service-summary.csv"),"w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=sf); w.writeheader(); w.writerows(summary)
invalid=[r for r in rows if not int(r["valid_trial"])]
if invalid:
    path=os.path.join(root,"invalid-service-trials.csv")
    with open(path,"w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(invalid)
    print(f"error: {len(invalid)} service trials have missing/non-positive throughput; see {path}",file=sys.stderr)
    for r in invalid[:12]:
        print(f"  {r['run_id']}: {r['invalid_reason']} ({r['client_output']})",file=sys.stderr)
    raise SystemExit(2)
print(f"wrote {len(rows)} service trials and {len(summary)} grouped summaries")
