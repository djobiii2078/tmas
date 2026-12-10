#!/usr/bin/env python3
import csv,re,sys
src,out,comm=sys.argv[1:4]
pid_filter=set(sys.argv[4].split(",")) if len(sys.argv)>4 and sys.argv[4] else set()
decision=re.compile(r"sched_(?:tmas|scam)_decision:\s+(?P<body>.*)")
key_value=re.compile(r"(?P<key>[A-Za-z0-9_]+)=(?P<value>-?\d+)")
migrate=re.compile(r"sched_migrate_task:\s+comm=(?P<comm>\S+) pid=(?P<pid>\d+) prio=\d+ orig_cpu=(?P<src>\d+) dest_cpu=(?P<dst>\d+)")
fields=["kind","pid","path","src","dst","src_load","dst_load","pressure","imbalance","cache_cost","fixed_cost","total_cost","block","memoized","enforced","streak","reuse_left","context","benefit","src_wait_ns","dst_wait_ns","private_cost","coherence_cost","l1_replacements","l2_demand_hits"]
with open(out,"w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
    for line in open(src,errors="replace"):
        m=decision.search(line)
        if m:
            r={item.group("key"):item.group("value") for item in key_value.finditer(m.group("body"))}
            if "src_cpu" in r: r["src"]=r.pop("src_cpu")
            if "dst_cpu" in r: r["dst"]=r.pop("dst_cpu")
            if "pid" not in r or "block" not in r: continue
            if pid_filter and r["pid"] not in pid_filter: continue
            r["kind"]="candidate"; w.writerow(r); continue
        m=migrate.search(line)
        if (m and (comm=="*" or m.group("comm").startswith(comm)) and
                (not pid_filter or m.group("pid") in pid_filter)):
            r={"kind":"migration",**m.groupdict()}; r.pop("comm",None); w.writerow(r)
