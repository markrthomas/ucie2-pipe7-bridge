#!/usr/bin/env python3
"""Seeded random regression driver (build / run / triage / replay).

Sim: the existing PyUVM roundtrip env (Verilator) with its 3-way scoreboard (recovered == driven, DUT TxData ==
framing model, deframe(DUT stream) == driven).  No new checker: only the shared vector stimulus is randomised.
See README.md for the contract.  Usage: rr.py build | run -n N -j J [-s SEED] | triage RUN | replay
"""
import argparse
import concurrent.futures as cf
import datetime
import json
import os
import random
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
BUILD = os.path.join(HERE, "build")
SIM = os.path.join(BUILD, "sim")
RUNS = os.path.join(HERE, "runs")
CORPUS = os.path.join(HERE, "corpus.json")
PYUVM = os.path.join(ROOT, "dv", "pyuvm")
GEN = os.path.join(ROOT, "dv", "common", "vectors", "gen_vectors.py")
TIMEOUT = int(os.environ.get("RR_JOB_TIMEOUT", "300"))


def cfg_for(seed):
    """Knob set derived deterministically from the seed: flit count 1..40.

    Any length, including partial 8-block gearbox groups (LEN % 8 != 0): the framer flushes the tail as a
    zero-padded word at the end of the burst (README B1, landed 2026-12-29). Before B1 this was 8 * randint(1, 5),
    so a seed now maps to a different length; corpus entries pin their own `config`."""
    rng = random.Random(seed ^ 0x5EED)
    c = {"len": rng.randint(1, 40)}
    # B2/B3 timing knobs: a SEPARATE rng, so `len` (and every pre-existing seed -> len mapping) is unchanged.
    # gap_max <= 4: a gap of >= 5 lclk cycles ends the Gen5 burst (datapath drain window) and the single-burst
    # framing model no longer applies (README B2b). Each group is off (0) for ~1/3 of the seeds so plain back-to-back traffic stays in the mix.
    kr = random.Random(seed ^ 0xB2B3)
    for pct, lo, hi, mx, mlo, mhi in (("gap_pct", 5, 60, "gap_max", 1, 4), ("rxb_pct", 5, 60, "rxb_max", 1, 4)):
        on = kr.randrange(3) != 0
        c[pct], c[mx] = (kr.randint(lo, hi), kr.randint(mlo, mhi)) if on else (0, 0)
    c["ack_dly"] = kr.randint(1, 6) if kr.randrange(3) != 0 else 0
    return c


KNOBS = ("gap_pct", "gap_max", "rxb_pct", "rxb_max", "ack_dly")


def run_pclk(c):
    """Cycles to trace/drain: the B1 budget plus worst-case B2 gap cycles and B3 rx bubbles (~2 words per flit)."""
    return 160 + 40 * c["len"] + c["len"] * c.get("gap_max", 0) + 3 * c["len"] * c.get("rxb_max", 0)


def cfg_str(c):
    return " ".join(f"{k}={v}" for k, v in sorted(c.items()))


def parse_cfg(s):
    c = {k: int(v) for k, v in (kv.split("=") for kv in s.split())}
    for k in KNOBS:
        c.setdefault(k, 0)          # corpus entries that predate B2/B3 carry only len= -> plain schedule
    return c


def repro_cmd(seed, c):
    extra = "".join(" --" + k.replace("_", "-") + " " + str(c[k]) for k in KNOBS if c.get(k))
    return f"python3 dv/random/rr.py job --seed {seed} --len {c['len']}{extra}"


def build():
    os.makedirs(BUILD, exist_ok=True)
    r = subprocess.run(["make", "-C", PYUVM, f"SIM_BUILD={SIM}", os.path.join(SIM, "Vtop")],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    open(os.path.join(BUILD, "build.log"), "w").write(r.stdout)
    if r.returncode or not os.path.exists(os.path.join(SIM, "Vtop")):
        print(r.stdout[-2000:])
        print("rr-build: FAILED (see dv/random/build/build.log)")
        return 1
    print("rr-build: OK ->", os.path.relpath(SIM, ROOT))
    return 0


_COCOTB2_ENV = None


def cocotb_runtime_env():
    """Simulator env that cocotb's own Makefile would export (we run the Vtop binary directly).

    cocotb 1.x reads MODULE / TOPLEVEL / RANDOM_SEED.  cocotb 2.x renamed them (COCOTB_TEST_MODULES /
    COCOTB_TOPLEVEL / COCOTB_RANDOM_SEED) and also needs PYGPI_PYTHON_BIN and GPI_USERS ("<libpython>;<pygpi
    entry point>") - without them every job fails before the test starts (CI installs cocotb 2.x; local pins 1.9.2).
    Both name sets are set; the 2.x-only pair is added when cocotb_tools.config exists."""
    global _COCOTB2_ENV
    if _COCOTB2_ENV is None:
        _COCOTB2_ENV = {}
        def q(arg):
            r = subprocess.run([sys.executable, "-m", "cocotb_tools.config", arg], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
            return r.stdout.strip() if r.returncode == 0 else ""
        pybin, libpy, entry = q("--python-bin"), q("--libpython"), q("--pygpi-entry-point")
        if pybin and libpy and entry:
            _COCOTB2_ENV = {"PYGPI_PYTHON_BIN": pybin, "GPI_USERS": f"{libpy};{entry}"}
    return dict(_COCOTB2_ENV)


def run_job(seed, c, outdir):
    """Run one seed. Returns (status, signature, logpath)."""
    os.makedirs(outdir, exist_ok=True)
    log = os.path.join(outdir, "sim.log")
    vec = os.path.join(outdir, "fdi_flits.vec")
    g = subprocess.run([sys.executable, GEN, "--profile", "random", "--n", str(c["len"]), "--seed", str(seed),
                        "--out", vec], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if g.returncode:
        open(log, "w").write(g.stdout)
        return "FAIL", "harness: vector generation failed", log
    exe = os.path.join(SIM, "Vtop")
    if not os.path.exists(exe):
        open(log, "w").write("no sim binary; run make rr-build\n")
        return "FAIL", "harness: sim binary missing (run make rr-build)", log
    env = dict(os.environ)
    env.update({
        "MODULE": "test_roundtrip", "TOPLEVEL": "ucie2_pipe7_bridge", "TOPLEVEL_LANG": "verilog",
        "COCOTB_TEST_MODULES": "test_roundtrip", "COCOTB_TOPLEVEL": "ucie2_pipe7_bridge",
        "VEC": vec, "RUN_PCLK": str(run_pclk(c)),
        "RR_SEED": str(seed), "RR_GAP_PCT": str(c.get("gap_pct", 0)), "RR_GAP_MAX": str(c.get("gap_max", 0)),
        "RR_RXB_PCT": str(c.get("rxb_pct", 0)), "RR_RXB_MAX": str(c.get("rxb_max", 0)),
        "RR_ACK_DLY": str(c.get("ack_dly", 0)), "TRACE_DIR": outdir, "RANDOM_SEED": str(seed),
        "COCOTB_RANDOM_SEED": str(seed),
        "COCOTB_RESULTS_FILE": os.path.join(outdir, "results.xml"),
        "PYTHONPATH": os.pathsep.join([PYUVM, os.path.join(ROOT, "dv/common/models"),
                                       os.path.join(ROOT, "dv/common/vectors"), env.get("PYTHONPATH", "")]),
    })
    env.update(cocotb_runtime_env())
    try:
        p = subprocess.run([exe, "--timing", "-Wno-fatal"], cwd=outdir, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, timeout=TIMEOUT)
        out, rc = p.stdout, p.returncode
    except subprocess.TimeoutExpired as e:
        out, rc = (e.stdout if isinstance(e.stdout, str) else "") + f"\nTIMEOUT after {TIMEOUT}s\n", None
    open(log, "w").write(out)
    if rc is None:
        return "FAIL", "harness: timeout", log
    if rc == 0 and re.search(r"TESTS=1 PASS=1 FAIL=0", out):
        return "PASS", "", log
    return "FAIL", signature(out), log


def signature(out):
    # scoreboard (env.py check_phase) failure: "AssertionError: <summary>:" then one line per failed check
    m = re.search(r"AssertionError: ([^\n]*)\n\s+([^\n]+)", out)
    if m:
        return re.sub(r"\s+", " ", f"{m.group(1)} {m.group(2)}").strip()[:200]
    for pat in (r"\[SB\][^\n]*(?:FAIL|MISMATCH|mismatch|ERROR)[^\n]*", r"(?:Assertion|[A-Za-z]*Error)[^\n]*",
                r"(?:UVM_ERROR|UVM_FATAL)[^\n]*", r"\bFAIL\b[^\n]*"):
        m = re.search(pat, out)
        if m:
            return re.sub(r"\s+", " ", m.group(0)).strip()[:200]
    return "unknown failure (no recognised check line; rc!=0 or no PASS summary)"


def norm_sig(s):
    s = re.sub(r"0x[0-9a-fA-F]+|\b[0-9a-fA-F]{8,}\b", "<H>", s)
    return re.sub(r"\d+", "<N>", s)


def run(n, jobs, base):
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rd = os.path.join(RUNS, ts)
    os.makedirs(rd, exist_ok=True)

    def one(i):
        seed = base + i
        c = cfg_for(seed)
        st, sig, log = run_job(seed, c, os.path.join(rd, f"job{i:04d}"))
        return {"job": i, "seed": seed, "config": cfg_str(c), "status": st, "signature": sig,
                "log": os.path.relpath(log, ROOT), "repro": repro_cmd(seed, c)}

    with cf.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        res = list(ex.map(one, range(n)))
    with open(os.path.join(rd, "results.jsonl"), "w") as f:
        for r in res:
            f.write(json.dumps(r) + "\n")
    fails = sum(r["status"] == "FAIL" for r in res)
    print(f"rr run: {os.path.relpath(rd, ROOT)} seed_base={base} jobs={n} fail={fails}")
    return 1 if fails else 0


def triage(rd):
    rd = os.path.abspath(rd)
    rows = [json.loads(line) for line in open(os.path.join(rd, "results.jsonl")) if line.strip()]
    fails = [r for r in rows if r["status"] == "FAIL"]
    cl = {}
    for r in fails:
        cl.setdefault(norm_sig(r["signature"]), []).append(r)
    out = {"run": os.path.relpath(rd, ROOT), "jobs": len(rows), "failing": len(fails), "clusters": [
        {"signature": s, "count": len(v), "example_seed": v[0]["seed"], "configs": sorted({x["config"] for x in v}),
         "repro": v[0]["repro"], "log": v[0]["log"]} for s, v in sorted(cl.items(), key=lambda kv: -len(kv[1]))]}
    json.dump(out, open(os.path.join(rd, "triage.json"), "w"), indent=1)
    for c in out["clusters"]:
        print(f"{c['count']:4d} x [{c['signature']}]  repro: {c['repro']}")
    print(f"rr triage: {out['failing']} failing job(s) of {out['jobs']} in {len(out['clusters'])} cluster(s)")
    return 0


def replay():
    corpus = json.load(open(CORPUS)) if os.path.exists(CORPUS) else []
    bad = 0
    for e in corpus:
        c = parse_cfg(e["config"])
        st, sig, log = run_job(int(e["seed"]), c, os.path.join(BUILD, "replay", str(e.get("id", e["seed"]))))
        fixed = bool(e.get("fixed")) or e.get("status") == "fixed"
        gate = "GATE-FAIL" if (fixed and st != "PASS") else "ok"
        bad += gate != "ok"
        print(f"replay {e.get('id', e['seed'])}: {st} fixed={fixed} {gate} {sig}")
        if gate != "ok" and bad == 1 and os.path.exists(log):
            # first gate failure only: enough log for a CI reader without downloading artifacts
            tail = open(log, errors="replace").read().splitlines()[-15:]
            print(f"  --- last {len(tail)} lines of {os.path.relpath(log, ROOT)} ---")
            print("\n".join("  " + l for l in tail))
    print(f"rr replay: entries={len(corpus)} gate_failures={bad}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("build")
    r = sp.add_parser("run")
    r.add_argument("-n", type=int, default=10)
    r.add_argument("-j", type=int, default=2)
    r.add_argument("-s", "--seed", default="1")
    t = sp.add_parser("triage")
    t.add_argument("run")
    sp.add_parser("replay")
    j = sp.add_parser("job")
    j.add_argument("--seed", type=lambda x: int(x, 0), required=True)
    j.add_argument("--len", type=int, required=True)
    for k in KNOBS:
        j.add_argument("--" + k.replace("_", "-"), type=int, default=0)
    a = ap.parse_args()
    if a.cmd == "build":
        return build()
    if a.cmd == "run":
        return run(a.n, a.j, int(a.seed, 0))
    if a.cmd == "triage":
        return triage(a.run)
    if a.cmd == "replay":
        return replay()
    st, sig, log = run_job(a.seed, dict({"len": a.len}, **{k: getattr(a, k) for k in KNOBS}),os.path.join(BUILD, "job", str(a.seed)))
    print(st, sig, log)
    return 0 if st == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
