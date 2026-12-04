#!/usr/bin/env python3
"""One-time converter: the pre-kit ucie2 metrics store (tools/metrics_collect.py, schema user_version 2: one wide
`runs` row per run + `formal_jobs`) -> the dv-swarm-kit metrics schema (runs + metrics rows).

  python3 metrics/legacy/convert_ucie2_v2.py metrics/legacy/ucie2_store_v2.db metrics/metrics.db

Every value keeps its provenance: status pass/fail/not-run -> PASS/FAIL/NOT_RUN; *_source measured/estimated ->
kind measured/estimated, 'none' -> not_attributable (value NULL).  Row names match what the kit collector writes
for this repo (metrics/metrics.json banners), so trends continue across the switch.  Run once (2026-12-03, kit
v0.6.0 migration); kept for provenance next to the original store.
"""
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TIERS = [("lint", "lint"), ("pyuvm", "pyuvm"), ("fcov", "fcov"), ("uvm", "uvm"),
         ("trace_compare", "trace-compare"), ("coverage", "coverage"), ("formal", "formal")]
ST = {"pass": "PASS", "fail": "FAIL", "not-run": "NOT_RUN"}
KIND = {"measured": "measured", "estimated": "estimated", "none": "not_attributable"}


def main(src, dst):
    sys.path.insert(0, os.path.dirname(HERE))
    sys.dont_write_bytecode = True
    import collect                                    # the kit collector: schema + migration
    con = collect.open_db(dst)
    s = sqlite3.connect(src)
    s.row_factory = sqlite3.Row
    n = 0
    for r in s.execute("SELECT * FROM runs ORDER BY id"):
        r = dict(r)
        note = "; ".join(x for x in [r.get("notes"), f"converted from the pre-kit store (row {r['id']}, "
                                     f"row source {r['source']})", r.get("regression_notes")] if x)
        cur = con.execute("INSERT INTO runs (ts_utc, git_sha, git_branch, git_dirty, host, tools, note, run_key, trig, "
                          "collector_ver, regressions) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (r["ts_utc"], r["git_sha"], r["git_branch"], r["git_dirty"], r["env"], "{}", note,
                           f"{r['git_sha']}/{r['env']}/{r['ts_utc']}", r["env"], "ucie2-tools-metrics_collect",
                           r.get("regressions")))
        rid = cur.lastrowid

        def add(cat, name, v, unit, kind, status=None, source="pre-kit store", detail=None, scope=""):
            if kind == "not_attributable":
                v = None
            con.execute("INSERT INTO metrics (run_id, category, name, value, unit, status, kind, source, detail, "
                        "scope) VALUES (?,?,?,?,?,?,?,?,?,?)", (rid, cat, name, v, unit, status, kind, source,
                                                                 detail, scope))
        for key, tgt in TIERS:
            st, src_ = r[f"{key}_status"], r[f"{key}_source"]
            kind = KIND[src_]
            add("flow", f"make {tgt}", r[f"{key}_secs"], "s", kind if st != "not-run" else "not_attributable",
                ST[st], "pre-kit store", None if st != "not-run" else "tier not run")
            if r[f"{key}_secs"] is not None and st != "not-run":
                add("compute", "wall_s", r[f"{key}_secs"], "s", kind, scope=tgt)
        if r["total_secs"] is not None:
            add("compute", "wall_s", r["total_secs"], "s", "measured", detail="whole collect run")
        if r.get("collect_peak_rss_mb") is not None:
            add("compute", "peak_rss_mb", r["collect_peak_rss_mb"], "MiB", KIND[r["collect_source"]])
        if r["fcov_pct"] is not None:
            k = KIND[r["fcov_source"]]
            add("coverage", "fcov_pct", r["fcov_pct"], "%", k, None, "[FCOV] banner",
                f"{r['fcov_bins_hit']}/{r['fcov_bins_total']} bins")
            add("coverage", "fcov_bins_hit", r["fcov_bins_hit"], "bins", k, None, "[FCOV] banner")
        if r["coverage_line_pct"] is not None:
            add("coverage", "rtl_line_pct", r["coverage_line_pct"], "%", KIND[r["coverage_source"]], None, "[COV] banner")
        if r.get("coverage_branch_pct") is not None:
            add("coverage", "rtl_branch_pct", r["coverage_branch_pct"], "%", KIND[r["coverage_branch_source"]], None,
                "[COV] banner")
        if r["formal_jobs_total"] is not None:
            k = KIND[r["formal_source"]]
            add("formal", "jobs_total", r["formal_jobs_total"], "jobs", k, None, "[FORMAL] banners")
            add("formal", "jobs_run", r["formal_jobs_total"], "jobs", k, None, "[FORMAL] banners")
            add("formal", "jobs_pass", r["formal_jobs_passed"], "jobs", k,
                "PASS" if r["formal_jobs_passed"] == r["formal_jobs_total"] else "FAIL", "[FORMAL] banners")
        for j in s.execute("SELECT job, depth, status, source FROM formal_jobs WHERE run_id=?", (r["id"],)):
            add("formal", "bmc_depth", j["depth"], "depth", KIND[j["source"]], ST[j["status"]], "[FORMAL] banner",
                scope=j["job"])
        if r["trace_cycles"] is not None:
            add("test", "trace_cycles_identical", r["trace_cycles"], "cycles", KIND[r["trace_compare_source"]], "PASS",
                "trace_compare banner")
        if r.get("roundtrip_cycles") is not None:
            add("test", "roundtrip_cycles", r["roundtrip_cycles"], "cycles", KIND[r["roundtrip_cycles_source"]], None,
                "dv/pyuvm/build/bridge.trace rows")
        n += 1
    con.commit()
    print(f"converted {n} run(s) from {src} -> {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
