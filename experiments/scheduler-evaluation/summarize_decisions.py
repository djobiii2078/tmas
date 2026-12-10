#!/usr/bin/env python3
import csv,glob,os,re,sys
root=sys.argv[1]; output=[]
for p in sorted(glob.glob(os.path.join(root,"*.decisions.csv"))):
    rows=list(csv.DictReader(open(p))); cand=[r for r in rows if r["kind"]=="candidate"]; mig=[r for r in rows if r["kind"]=="migration"]
    stem=os.path.basename(p).replace(".decisions.csv",""); m=re.match(r"(.+)-r(\d+)$",stem); config,rep=(m.group(1),m.group(2)) if m else (stem,"0")
    output.append({"config":config,"rep":rep,"candidates":len(cand),"blocked":sum(int(r["block"]) for r in cand),"memoized":sum(int(r["memoized"]) for r in cand),"migrations":len(mig),"pressure_sum":sum(int(r["pressure"]) for r in cand)})
fields=["config","rep","candidates","blocked","memoized","migrations","pressure_sum"]
with open(os.path.join(root,"decision-summary.csv"),"w",newline="") as f: w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(output)
