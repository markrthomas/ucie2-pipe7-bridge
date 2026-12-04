#!/usr/bin/env python3
"""ucie2-pipe7-bridge: repo-specific metrics rows for the shared kit collector (metrics/collect.py).
[repo-owned: the kit never overwrites this file]

collect(r, ctx): formal job totals from this run's [FORMAL] banners, and the PyUVM round-trip simulated cycle count
(data rows of dv/pyuvm/build/bridge.trace) - only when `pyuvm` ran in this collection and passed, so a stale trace
from an older checkout is never reported as this commit's number.  The emitter is only read, never touched.
Everything else (tier status, fcov / coverage / formal banners, the uvm gate-log fallback) is declarative in
metrics/metrics.json.
"""
import os
import re


def collect(r, ctx):
    cap = os.path.join(ctx.root, "metrics", "_capture")
    fl = os.path.join(cap, "flow-formal.log")
    if "formal" in ctx.ran_flows and os.path.exists(fl):
        jobs = re.findall(r"^\[FORMAL\]\s+(\S+):\s+BMC depth (\S+) (PASSED|FAILED)", open(fl, errors="replace").read(), re.M)
        if jobs:
            ok = sum(1 for j in jobs if j[2] == "PASSED")
            src = "metrics/_capture/flow-formal.log [FORMAL] banners"
            r.add("formal", "jobs_total", float(len(jobs)), "jobs", "measured", None, src)
            r.add("formal", "jobs_run", float(len(jobs)), "jobs", "measured", None, src)
            r.add("formal", "jobs_pass", float(ok), "jobs", "measured", "PASS" if ok == len(jobs) else "FAIL", src,
                  f"{ok}/{len(jobs)} job(s) PASSED")
    tr = os.path.join(ctx.root, "dv", "pyuvm", "build", "bridge.trace")
    pl = os.path.join(cap, "flow-pyuvm.log")
    if "pyuvm" in ctx.ran_flows and os.path.exists(pl):
        passed = re.search(r"TESTS=\d+\s+PASS=[1-9]\d*\s+FAIL=0", open(pl, errors="replace").read())
        if passed and os.path.exists(tr):
            n = sum(1 for ln in open(tr, errors="replace") if ln.strip())
            if n > 1:
                r.add("test", "roundtrip_cycles", float(n - 1), "cycles", "measured", None,
                      "dv/pyuvm/build/bridge.trace", "simulated cycles = trace data rows (header excluded)")
        elif passed:
            r.add("test", "roundtrip_cycles", kind="not_attributable", source="dv/pyuvm/build/bridge.trace",
                  detail="pyuvm passed but left no per-cycle trace")
