# ucie2-pipe7-bridge

<!-- hardware-use-disclaimer -->
> **Disclaimer: not for use in real hardware as is.** This repository is a design-verification
> and research project. Its RTL, testbenches and models are based on UCIe 2.0 (UCIe Consortium), PCI Express (PCI-SIG) and the Intel PIPE 7.1 specification. It must not be used
> in a real hardware project (silicon, FPGA or any shipping product) unless that project meets the
> requirements of those standards: obtaining the specifications under their terms, and any
> membership, licensing, compliance or conformance testing and certification the standards
> bodies require. Passing the tests here does not establish compliance with any standard. The
> material is provided as is, without warranty of any kind.

RTL bridge from a **UCIe 2.0 FDI** (Flit-Aware Die-to-Die Interface,
controller-facing) to a **PCIe PIPE 7.1 MAC-facing** interface, verified by two
independently-authored, **cycle-accurate** testbenches (PyUVM-on-cocotb and
SystemVerilog UVM-on-Verilator).

> **Status:** Phases A–I complete — a full **Gen5 + Gen6** datapath verified by both
> cycle-accurate TBs (PyUVM + SV UVM), back-to-back two-bridge integration, the
> byte-identical trace cross-check, coverage, formal, metrics/dashboard, CI, and
> Railway + Codespaces runners, all green. **Phase I — design completion** is
> **done** — all four FLAGGED spec items resolved, error/recovery paths, Gen6
> end-to-end + rate switch, coverage closure, and H3b (full-duplex SV UVM + the
> B2B trace gate + long-burst seam proof): see
> **`docs/phase_i_design_completion.md`** and the AI handoff
> **`docs/AI_RESTART.md`**. Remaining future increments are tracked as **Phase J**
> (`PLAN.md` §7, detail in **`docs/phase_j_future_increments.md`**). Full plan in
> **`PLAN.md`**; orientation in **`CLAUDE.md`**.

> **New here?** **[`docs/TUTORIAL.md`](docs/TUTORIAL.md)** is a hands-on,
> start-to-finish tour of this environment — what runs where (local / CI /
> remote), every gate, and a troubleshooting table. For the design and testbench
> *internals* (RTL block-by-block + how the two TBs cross-check), read
> **[`docs/DESIGN_AND_TB_TUTORIAL.md`](docs/DESIGN_AND_TB_TUTORIAL.md)**.

## Architecture (target)

```mermaid
flowchart LR
    PL["PCIe controller<br/>Protocol Layer"]
    subgraph BR["ucie2_pipe7_bridge"]
      direction TB
      FDI["FDI flit TX/RX<br/>+ flow control<br/>+ state FSM"]
      CDC["FDI-clk &lt;-&gt; PCLK<br/>CDC elastic buffer"]
      DP["rate-aware datapath<br/>Gen5 128b/130b gearbox<br/>Gen6 PAM4 FLIT"]
      MAC["PIPE MAC ctrl FSM<br/>+ mgmt/sideband regfile"]
      FDI --> CDC --> DP --> MAC
    end
    PHY["PIPE 7.1 PHY (MAC-facing)"]
    PL <-->|FDI| FDI
    MAC <-->|PIPE 7.1| PHY
```

## Verification at a glance

The RTL is held honest by **two independently-authored** cycle-accurate TBs driven
from one shared vector, each self-checked against a shared golden model, with their
per-cycle traces diffed byte-for-byte:

```mermaid
flowchart TB
    VEC["shared vectors<br/>dv/common/vectors/build/"]
    GM["shared golden model<br/>dv/common/models/"]
    DUT["ucie2_pipe7_bridge<br/>(same RTL)"]
    subgraph PY["PyUVM-on-cocotb — local + CI"]
      PYT["test + scoreboard"] --> PYTR["bridge.trace"]
    end
    subgraph SV["SV UVM-on-Verilator — CI / Railway"]
      SVT["test + scoreboard"] --> SVTR["bridge.trace"]
    end
    VEC --> PYT
    VEC --> SVT
    PYT --> DUT
    SVT --> DUT
    GM -. "self-check" .-> PYT
    GM -. "self-check" .-> SVT
    PYTR --> TC["tools/trace_compare.py<br/>byte-for-byte per-cycle diff"]
    SVTR --> TC
```

Block-by-block internals of both the design and the TBs are in
**[`docs/DESIGN_AND_TB_TUTORIAL.md`](docs/DESIGN_AND_TB_TUTORIAL.md)**.

## Layout

| Path | What |
|------|------|
| `rtl/` | SystemVerilog RTL (bridge top + package) |
| `dv/pyuvm/` | PyUVM-on-cocotb tier (runs locally + CI) |
| `dv/harness/` | back-to-back (B2B) wrapper tops: two bridges joined at PIPE / at FDI (`make b2b`) |
| `dv/uvm/sv/b2b/` | SV UVM tier for the B2B configs (interfaces, drivers, monitors, scoreboards, tops) |
| `dv/uvm/{sv,vlt,vcs}/` | SV UVM env (one class per file, Cookbook-style), Verilator `--binary` flow, VCS mirror |
| `dv/uvm/sv/{fdi_agent,pipe_agent,env,test}/` | per-class UVM sources (agents, env, test) — see below |
| `dv/uvm/sv/ucie2_pipe7_sva.sv` | bound SVA checker on the bridge boundary (see below) |
| `dv/uvm/eda_playground/` | generated paste-ready EDA Playground bundle (`make eda-playground`) |
| `tools/gen_eda_playground.py` | EDA Playground bundle generator + `make eda-check` drift-guard |
| `dv/common/models/` | shared golden model + trace-format contract |
| `tools/trace_compare.py` | cycle-accurate PyUVM-vs-UVM trace diff |
| `tools/coverage_report.py` | `make coverage` report (`[COV] line=NN.N%`, `[COV] branch=NN.N%`) |
| `dv/waves/` | curated GTKWave layouts (`default.gtkw`) — **committed**; the dumps are not |
| `dv/waves/viewer/wave_viewer.html` | vendored self-contained browser waveform viewer (the `make wave-web` template) |
| `tools/wave_check.py` | `make wave-check` layout drift-guard (`fst2vcd`-resolved net paths) |
| `tools/wave_web.py` | `make wave-web` bundler: dump + viewer → one offline HTML file |
| `formal/` | SymbiYosys BMC wrappers + `.sby` jobs (`make formal`, see below) |
| `tools/formal_run.sh`, `tools/formal_prep.py` | `make formal` driver + yosys-frontend source shim |
| `metrics/` | committed metrics store (`schema.sql` @ `user_version = 2`, `metrics.db`) + generated `dashboard.html` |
| `metrics/` (dv-swarm-kit) | `make metrics` collector + `make dashboard` generator; repo specifics in `metrics/metrics.json`, `metrics/collect_local.py` |
| `docs/` | spec cross-check, verification plan |
| `.devcontainer/`, `Dockerfile*`, `.railway/` | Codespaces, containers, Railway |

## Quick start (local, ~8 GB host)

> Cross-repo `make` target names (`test`/`check`/`regress`/`ci`, …) that this
> repo aliases onto its own tiers are documented in
> [`DV_STANDARDS.md`](DV_STANDARDS.md).

```bash
make tools       # check the toolchain, install what is MISSING (apt + pip)
make tools-check # report only, install nothing (exit non-zero if a CORE tool is absent)
# Core (lint/pyuvm/fcov) is apt verilator/iverilog + pip cocotb/pyuvm/cocotb_coverage;
# formal (yosys/z3/sby) and waves (gtkwave) are optional. The from-source UVM-capable
# Verilator (only for the CI/Railway `make uvm` --binary gate) is opt-in and slow:
make tools TOOLS_HEAVY=1   # also build Verilator >=5.050 from source into ~/verilator
# See "Toolchain policy". Logic: tools/check_tools.sh.

make lint       # RTL strict lint (Verilator -Wall)
make pyuvm      # PyUVM-on-cocotb tier (default round-trip; needs a cocotb simulator)

# The default round-trip test drives a SEEDED-RANDOM flit sequence of adjustable
# length. Both testbenches read ONE generated vector (dv/common/vectors/build/), so
# the cycle-accurate cross-check stays byte-identical. Knobs:
make pyuvm LEN=64              # 64 random flits (default 8)
make pyuvm SEED=42            # a different fixed sequence (default seed 0xC0FFEE)
make pyuvm SEED=random       # a fresh sequence each run (prints the seed)
make pyuvm PROFILE=ramp      # the directed 0x1000+i / 0xABCD0000+i ramp (regression)
# The FDI driver honors pl_trdy backpressure, so any length round-trips without
# dropping flits; RUN_PCLK (trace/drain cycles) auto-scales with LEN.

make b2b        # back-to-back two-bridge configs (PyUVM) — see "Back-to-back" below
make b2b LEN=64 # same LEN/SEED/PROFILE knobs as the single-bridge round-trip

# SV UVM env: LINT ONLY locally (the full --binary build OOMs a small box).
# Needs a UVM-capable Verilator >= 5.050 + its bundled UVM lib:
make lint-uvm VERILATOR=~/verilator/bin/verilator \
              UVM_HOME=~/verilator/test_regress/t/uvm
```

The heavy gates run in **CI / the Railway container**, not locally:

```bash
make uvm            # full SV UVM --binary build + run   (CI/Railway)
make trace-compare  # cycle-accurate cross-check          (CI/Railway)
```

Two post-gate, additive tiers round it out (never part of the gate):

```bash
make coverage       # [COV] line=NN.N% + [COV] branch=NN.N%  (advisory RTL coverage)
make formal         # [FORMAL] <job>: BMC depth N PASSED   (SymbiYosys BMC)
```

…and, off the gate entirely, waveforms (see "Waveform debugging" below):

```bash
make waves          # [WAVES] wrote build/waves/test_roundtrip.fst (fresh random SEED;
                    #   [VEC] prints it, SEED=<value> replays)
make wave           # same, then open it in GTKWave with dv/waves/default.gtkw, zoomed to fit
make wave-check     # [WAVES] wave-check: … every path resolves
make wave-web       # bundle that same dump into ONE offline build/waves/*.html
```

…plus the post-gate metrics store and its offline dashboard:

```bash
make metrics        # [METRICS] regressions: N (advisory) + row #N appended
make dashboard      # [DASH] wrote metrics/dashboard.html (trends, filter/sort,
                    #        per-tier drill-down, git_sha → commit links)
```

## Back-to-back (B2B) two-bridge configs

Beyond the single-bridge round-trip, two `ucie2_pipe7_bridge` instances can be
wired **back-to-back** so a payload traverses a *complete* protocol hop through a
real seam instead of the PHY self-loopback. A thin wrapper top in `dv/harness/`
does the join (cocotb needs one TOPLEVEL); the PyUVM tests reuse the shared
stimulus vector, so `LEN` / `SEED` / `PROFILE` apply exactly as for `make pyuvm`.

```bash
make b2b-ucie   # UCIe → [bridge A] → PCIe ══ PCIe → [bridge B] → UCIe
make b2b-pcie   # PCIe → [bridge A] → UCIe ══ UCIe → [bridge B] → PCIe
make b2b        # both
```

| Config | Wrapper | Join (middle) | External ends | Stimulus / observation |
|--------|---------|---------------|---------------|------------------------|
| `b2b-ucie` | `b2b_ucie_pcie_ucie.sv` | **PCIe** link (A.tx_data → B.rx_data) | UCIe/FDI | drive FDI flits into A; recover FDI flits out of B |
| `b2b-pcie` | `b2b_pcie_ucie_pcie.sv` | **UCIe** FDI seam (A.pl_data → B.lp_data) | PCIe/PIPE | inject a framed PIPE word stream into A.rx_data; recover the re-framed stream out of B.tx_data |

```mermaid
flowchart TB
    subgraph UP["b2b-ucie — joined at the PIPE seam"]
      direction LR
      U1["FDI flit in"] --> BA1["bridge A"]
      BA1 -->|"A.tx_data ══ B.rx_data"| BB1["bridge B"]
      BB1 --> U2["FDI flit out"]
    end
    subgraph PU["b2b-pcie — joined at the FDI seam"]
      direction LR
      P1["PIPE words in"] --> BA2["bridge A"]
      BA2 -->|"A.pl_data ══ B.lp_data"| BB2["bridge B"]
      BB2 --> P2["PIPE words out"]
    end
```

Each also has a **full-duplex** variant — `make b2b-ucie-fd` / `make b2b-pcie-fd`
(both folded into `make b2b`) — driving and checking **both directions at once**
over the joined link (PyUVM tier; verified LEN=8/32). The base configs below are
**unidirectional (A→B)**; the
`b2b-pcie` config exercises the RX-inject path flagged in `PLAN.md` §2 — a legal,
block-aligned PIPE word stream (the independent Python framer's output) is played
straight into a bridge's deframer.

Each config uses its own `SIM_BUILD` (`dv/pyuvm/b2b_{ucie,pcie}_build/`), so it
never collides with the single-bridge `sim_build` or the other config. The
cross-check is a **PyUVM scoreboard** (round-trip identity + independent
framing-model agreement + deframer health).

**SV UVM tier** (`dv/uvm/sv/b2b/`) — a second, independent implementation of both
configs, Cookbook-style one-class-per-file, each with its own interface / driver /
monitors / scoreboard / top. Same local/CI split as the single-bridge UVM tier:

```bash
make lint-b2b-uvm   # elaborate-only, both configs        [local, RAM-safe]
make uvm-b2b        # full --binary build + run, both      [CI / Railway]
```

Both tiers read the **same shared vectors**: `+VEC` (flits) for the UCIe config,
and a `+VEC_WORDS` framed PIPE word stream for the PCIe config — the SV side has no
framer, so `make gen-vectors` emits that stream from the shared `framing_model`
(single source of truth), and the PyUVM PCIe test reads the identical file. A
byte-identical PyUVM↔SV-UVM per-cycle trace gate for these configs is deferred
(PLAN Phase H3); the B2B tier is scoreboard-gated in both TBs for now.

## SV UVM env layout (Cookbook-style)

The SV UVM env is written UVM-Cookbook style — **one class per file**, pulled
into a single package (`dv/uvm/sv/ucie2_pipe7_uvm_pkg.sv`) via ordered
`` `include ``:

```
dv/uvm/sv/
  ucie2_pipe7_if.sv          boundary interface (FROZEN Item-0 signal set)
  ucie2_pipe7_sva.sv         bound SVA checker
  ucie2_pipe7_uvm_pkg.sv     package: localparams + ordered `include list
  tb_ucie2_pipe7.sv          top: clocks/reset, DUT + vif, run_test
  fdi_agent/   fdi_flit_item · fdi_sequencer · fdi_seq_lib · fdi_driver · fdi_monitor · fdi_agent
  pipe_agent/  pipe_monitor (tx) · phy_loopback · pipe_agent
  env/         bridge_scoreboard · bridge_env
  test/        ucie2_roundtrip_test   (the per-cycle trace emitter)
```

One package keeps every shared type (the `fdi_flit_item`, the package
localparams, the virtual interface) in one compilation unit. `test/
ucie2_roundtrip_test.sv` **is the sacred trace emitter**: its `run_phase` forks
the component timing tasks in a fixed order so the emitted per-cycle trace stays
byte-identical to the PyUVM tier and `tools/trace_compare.py` stays green — do
not change its orchestration.

## Run in EDA Playground

`make eda-playground` bundles the DUT + UVM testbench into paste-ready files
under `dv/uvm/eda_playground/` (a `design.sv` + `testbench.sv` pair for the two
panes, plus a single all-in-one file), flattening the UVM package's project
`` `include ``s so no include path is needed. See
`dv/uvm/eda_playground/README.md` for the tool/UVM settings.

```bash
make eda-playground   # [EDA] wrote 3 files … to dv/uvm/eda_playground
make eda-check        # fail if the committed bundle is stale (drift-guard)
```

This bundle is a **portability/demo artifact** — it is not part of the sacred
gate and cannot run `trace_compare`; the byte-identical cross-check lives in CI.

## Line coverage (advisory)

```bash
make coverage        # [COV] line=NN.N% + [COV] branch=NN.N%
                     #   -> build/coverage/{coverage.txt,annotated/}
make coverage COV_MIN=80   # same, but fail below the floor (not enabled yet)
```

`make coverage` re-runs **every directed PyUVM test that exercises the bridge RTL**
(`COV_TESTS`: the round-trip, `fcov`, `link_fsm`, `is_os`, `err_inject`, `gen6`,
`flit_cancel`, `mgmt`, the two block unit tests `mac_ctrl_pclk` and
`msgbus_framing`, and the four B2B configs), each with exactly the stimulus and
parameters of its own target, in its own Verilator `--coverage-line` build dir
(`dv/pyuvm/cov_build/<test>`, switched on only by `RTL_COVERAGE=1`) and its own
trace dir (`TRACE_DIR`), so the gate's builds and per-cycle traces are untouched.
`tools/coverage_report.py` merges the per-test datafiles (`build/coverage/parts/`):
per-instance points are merged by `(file, line)` and a line counts as covered when
any test hit it; only `rtl/` sources count, and branch points are reported
separately (never part of the `line=` number). The report also has a per-test
table: lines each test hits, and how many no other test reaches.

The three unit tests elaborate one RTL block on its own:
- `make mac-ctrl-pclk`: `pipe7_mac_ctrl_fsm` with `PCLK_IS_PHY_INPUT=1`. The bridge
  ties that parameter to 0, so the PCLK-input Rate/Width handshake (PclkChangeOk ->
  PclkChangeAck -> PhyStatus) and its watchdog are only reachable this way.
- `make msgbus-framing`: `pipe7_msgbus_master`, checking the M2P bytes (opcode,
  address split, data) for read / uncommitted write / committed write. The
  bridge-level tests issue those requests but never checked the bytes.
- `make flush-tail`: `pipe7_mac_datapath_ra` at `PIPE_WIDTH` 80 and 160, with a PHY
  loopback that carries Electrical Idle. Two back-to-back 7-block bursts (a partial
  word each) must come back in order: the framer flushes each tail as a zero-padded
  word, and the deframer drops the padding on RxElecIdle. A negative control holds
  RxElecIdle low and requires the second burst to be corrupted.

All three were mutation-tested (a wrong PclkChangeAck / swapped write opcodes /
a framer that never flushes fail them) and run in CI (`uvm-verilator.yml`).

**Waivers** (`dv/coverage_waivers.txt`, `--waivers`): points Verilator cannot count
or that cannot be reached, each with its reason. A waived point is removed from both
the covered and the total count, listed in the report, and the banner always shows
the unwaived figure too. A waiver whose point is hit or no longer exists is reported
(`[COV] WARNING`) and ignored. Today there are two: `pipe7_msgbus_master.sv:82-83`,
the `if/else return` lines of the `cmd_of()` function. Verilator `--coverage-line`
never increments points on such lines (reproduced standalone with 5.048), and
`cmd_of()` is checked functionally by `make msgbus-framing`.

A test that fails under coverage fails `make coverage`. A test whose Python module
is missing (`fcov` needs `cocotb_coverage`) prints `[COV] NOT RUN: ...` and is left
out of the merge, never scored as 0. Not included: `b2b-longburst` (it regenerates
the shared vector at another length) and the SV UVM tier (CI/Railway-only build).
"Lines" are Verilator's line coverage points (76 in `rtl/`), not raw source lines.

It is **additive and outside the gate** — it is not run by `lint`/`pyuvm`/`fcov`/
`uvm`/`trace-compare`, and in CI it is a post-gate step in `uvm-verilator.yml`
(after `trace-compare`, `continue-on-error: true`), so it can never perturb the
byte-identical cross-check.

Measured baseline (2026-12-05, all 14 tests, Verilator 5.048, cocotb 1.9.2):
**`[COV] line=100.0% (74/74 RTL lines; 2 waived, unwaived 74/76 = 97.4%)`** and
**`[COV] branch=100.0% (52/52)`**. The round-trip alone reaches 56.6%; `mgmt`
(10 lines) and `mac_ctrl_pclk` (2) add lines nothing else reaches. Only the
`line=` number is ever gateable (`COV_MIN`); the `branch=` banner is informational
and is what Phase G increment 1 records as `coverage_branch_pct`. The floor is
**advisory (report only)**; a `>= NN%` gate is set via `COV_MIN` once agreed —
deliberately *not* enabled. In GitHub CI the `uvm-verilator` job installs cocotb
2.x without `cocotb_coverage`, so there `fcov` is NOT RUN and the figure excludes
its lines (fcov reaches no line on its own any more, so it should match).

> If a cocotb build here dies with `ModuleNotFoundError: No module named
> 'encodings'`, that is a host quirk unrelated to this repo: cocotb exports
> `PYTHONHOME` for its embedded interpreter, which breaks the `/usr/bin/python3`
> that Verilator's `verilated.mk` hardcodes when the two are different versions.
> Work around it with `make pyuvm PYTHON3="$(command -v python3)"` (same for
> `make coverage`).

## Packet tracking (opt-in debug logging)

`PKT_TRACK=1` turns on **packet tracking** — extra `[PKT]` log lines that follow
each flit end-to-end through the bridge, in **both** testbenches:

```bash
make pyuvm PKT_TRACK=1            # PyUVM tier   (reads PKT_TRACK from the env)
make pyuvm PKT_TRACK=1 LEN=32     # combines with the LEN/SEED/PROFILE knobs
make uvm   PKT_TRACK=1            # SV UVM tier  (adds the +PKT_TRACK plusarg)  [CI/Railway]
```

Each flit is logged at every observation point, with a simulation timestamp so you
can correlate a payload across the hops:

```
[PKT] DRIVE   fdi flit #0    data=0x2c61…6615 is_os=0  @28.0ns   <- FDI TX (ingress)
[PKT] TXWORD  pipe word #0   data=0xb3e2…9856          @42.0ns   <- PIPE framer output
[PKT] LOCK    deframer reached block_locked            @48.0ns
[PKT] RECOVER fdi flit #0    data=0x2c61…6615          @56.0ns   <- FDI RX (egress)
…
[PKT] summary: driven=8 recovered=8 tx_words=13 sync_errors=0 block_locked=1
```

`DRIVE`/`RECOVER` carry the 128-bit FDI payload and its index; `TXWORD` the raw PIPE
word; `LOCK`/`SYNCERR` the deframer transitions. Because every line is a log call at
**zero simulation time** (no extra edge waits), packet tracking never shifts the
fixed cycle schedule: the byte-identical per-cycle trace (`build/bridge.trace`) and
the green gate are **unchanged** with it on, and there are **zero** `[PKT]` lines
when it is off (verified). It is a pure observability switch — off by default.

## Waveform debugging (off-gate)

```bash
make waves                  # dump build/waves/test_roundtrip.fst
make waves TEST=smoke       # …of a different test (dv/pyuvm/test_<TEST>.py)
make wave                   # dump, then open it in GTKWave with the layout
make wave-check             # drift-guard: every committed layout still resolves
make wave-web               # bundle that dump into ONE offline HTML file
```

```
[WAVES] wrote build/waves/test_roundtrip.fst (9597 bytes) from dv/pyuvm MODULE=test_roundtrip (Verilator FST, -DWAVES build)
[WAVES] open with: make wave TEST=roundtrip   layout: dv/waves/default.gtkw
[WAVES] wave-check: 1 layout(s), 50 net path(s), 1 dump(s) — every path resolves (hierarchy read with fst2vcd)
[WAVES] wrote build/waves/test_roundtrip.html (256304 bytes) — single self-contained file: inlined viewer + base64 VCD, 0 external resource ref(s) [none]
```

**Dumping is strictly opt-in and cannot reach the gate.** FST tracing is compiled
in only by the `ifeq ($(WAVES),1)` block in `dv/pyuvm/Makefile`, which only the
`waves`/`wave`/`wave-check` targets set. That block adds `-DWAVES --trace-fst
--trace-structs` to `COMPILE_ARGS` (compile only) and `--trace --trace-file …` to
`SIM_ARGS` (run only), and redirects the build into its own `dv/pyuvm/wave_build/`
— the same trick `RTL_COVERAGE=1` uses for `cov_build/`. A gate build therefore
still compiles with `VM_TRACE=0`, writes no dump, needs no GTKWave, and emits a
**byte-identical** `dv/pyuvm/build/bridge.trace`.

> Phase G increment 3 also **removed a wave leak from the gate**: `--trace` used
> to sit in the unconditional Verilator `EXTRA_ARGS`, and cocotb appends
> `EXTRA_ARGS` to *both* the verilate command *and* the simulation command — so
> every `make pyuvm` / `make fcov` silently compiled the VCD tracer in and wrote a
> ~170 KB `dv/pyuvm/dump.vcd`. The gate is wave-free again (and a little faster).

`dv/waves/` holds one **curated** GTKWave layout per debug target — start from
`dv/waves/default.gtkw`, which groups the round-trip end to end (FDI in → link
FSM → ingress → Gen5 framer → PIPE TX → loopback → PIPE RX → deframer → egress →
FDI out, plus MAC control and bridge status). `make wave` picks
`dv/waves/<TEST>.gtkw` if it exists and falls back to `default.gtkw`. The layouts
are committed; the **dumps** (`build/waves/*.fst`, `dv/pyuvm/wave_build/`) are
git-ignored build artifacts.

`make wave-check` is the drift-guard that keeps a curated layout from rotting: it
builds the target's dump if needed, reads that dump's **real** hierarchy with apt
GTKWave's `fst2vcd`, and fails naming `file:line` for any net path that no longer
resolves (or whose bit range moved). It is **dev-only and never on the gate**, and
it **skips with exit 0** — rather than claiming a pass — where `fst2vcd` is not
installed.

```
[WAVES] dv/waves/default.gtkw:126: dead net path 'ucie2_pipe7_bridge.link.state_qq[3:0]' — not in build/waves/test_roundtrip.fst
[WAVES] dv/waves/default.gtkw:127: 'tx_data' exists but its range [63:0] does not — dump has ['[79:0]']
[WAVES] wave-check FAILED: 2 dead path(s) in 1 layout(s) — re-curate them against a fresh `make waves` dump
```

Note that cocotb's Verilator main constructs the model as `new Vtop("")`, so the
dump's root scope is **unnamed**: a top-level port is `pclk`, not `TOP.pclk`, and
DUT internals are `ucie2_pipe7_bridge.<inst>.<net>`. `tools/wave_check.py` builds
paths the same way, which is why the committed layout and the checker agree.

To **re-curate** a layout, let GTKWave itself write it (so the names are exactly
what GTKWave resolves) — headless if you have no display:

```bash
make waves
xvfb-run -a gtkwave -a dv/waves/default.gtkw -S my_layout.tcl \
  build/waves/test_roundtrip.fst   # tcl: addSignalsFromList + /File/Write_Save_File
make wave-check                    # then re-prove it
```

Toolchain: Verilator's own FST writer + **apt `gtkwave`** (`Dockerfile.dev`, which
`.devcontainer/` builds, and the root `Dockerfile` for `fst2vcd`). Opening the GUI needs a display; `make wave-check` is the automatable half.

### Browser viewer — `make wave-web` (no desktop app, no X11)

GTKWave needs a display, which a Codespace does not have. `make wave-web` bundles
**the same `-DWAVES` dump** into a single self-contained HTML file you just open:

```bash
make waves && make wave-web        # -> build/waves/test_roundtrip.html
make wave-web TEST=smoke           # builds the dump itself if it is missing
```

```
[WAVES] wrote build/waves/test_roundtrip.html (256304 bytes) — single self-contained file: inlined viewer + base64 VCD, 0 external resource ref(s) [none]
[WAVES] source dump build/waves/test_roundtrip.fst (9597 bytes, the -DWAVES FST from `make waves`) -> 170712 bytes of VCD, 50 default signal(s) from dv/waves/default.gtkw
[WAVES] open it in a browser — offline, no CDN, no external fetch: file:///…/build/waves/test_roundtrip.html
```

- **One file, and it works offline.** Everything is inside it: the viewer's CSS
  and JS inline, and the waveform itself as base64. No CDN, no stylesheet link,
  no external script, no web font, no image, no async request. Copy it anywhere,
  attach it to an issue, open it with the network off.
- **That claim is checked, not asserted.** `tools/wave_web.py` re-scans the file
  it just wrote for every construct that would make a browser load something
  (using the same scanner as `make dashboard`) and prints the count — and
  **fails** if it is not zero, so a viewer that ever grew a CDN reference could
  not ship.
- **It is a small VCD viewer, not a WASM one — deliberately.** A vendored Surfer
  WASM build would be a multi-megabyte binary blob in the repo that nobody here
  can review; `dv/waves/viewer/wave_viewer.html` is a few hundred lines of
  dependency-free ES5 you can read. It gives you a signal tree with a filter, a
  waveform canvas (1-bit square waves, buses as hexagons with values, x/z
  highlighted), zoom/pan/fit, a click cursor plus a shift-click marker with Δ,
  a value-at-cursor column and hex/bin/udec radix. It is **not** GTKWave: no
  bundles, no expressions, no saved layouts, no analog traces. When you have a
  display, `make wave` is still the better tool.
- **No second dump path.** The FST is exactly the one `make waves` wrote; the
  conversion to VCD happens once, at bundle time, with apt GTKWave's `fst2vcd`
  (already an increment-3 dependency). The gate never sees any of it.
- **The default view is the curated layout.** It reuses `dv/waves/<TEST>.gtkw`
  (else `default.gtkw`) via the same reader `make wave-check` uses, so the page
  opens on the same 50 signals GTKWave would; `clear` / `default` and the tree
  let you change it. Group rows are not carried over — the viewer has no group
  concept.
- Output is git-ignored (`build/waves/`); the **template** is committed. Opening
  the template directly just says "no waveform bundled — run `make wave-web`".
- Large dumps: the VCD is inlined, so `--max-mb` (default 64) refuses to build a
  bundle that would no longer be one comfortably-openable file.

**Not yet extended to the SV UVM env.** `make waves-uvm` / `make wave-uvm` are
deliberately deferred: that flow needs the from-source UVM Verilator, which
neither this host nor the light CI job has, so a `$dumpfile` hook there could not
be built, run or proven. See `docs/phase_g_env_enhancements.md` (increment 3,
"Deferred"); tracked as **Phase J item J5** (`PLAN.md` §7 → Phase J).

## Formal (SymbiYosys BMC, post-gate)

```bash
make formal                       # all jobs
make formal FORMAL_JOBS=pipe7_gearbox   # one job
```

```
[FORMAL] pipe7_gearbox: BMC depth 12 PASSED
[FORMAL] pipe7_mac_ctrl_fsm: BMC depth 24 PASSED
[FORMAL] ucie2_fdi_link_fsm: BMC depth 24 PASSED
[FORMAL] 3 job(s) PASSED (bounded model check -- not an unbounded proof)
```

A **bounded** model check (BMC) of three tractable blocks, driven by
**SymbiYosys** over apt `yosys` + `z3`. Every DUT input is
free, so each property holds for **all** input sequences up to the stated depth.
This is **not** an unbounded proof: the banner reports `BMC depth N`, and nothing
here is `k`-induction.

The properties live in `formal/*_formal.sv` wrapper modules that only look at the
DUT's **port boundary** — **no RTL is edited** (yosys' Verilog frontend does not
resolve hierarchical references, so no internal signal is poked at either).

| Job | Block(s) | Proved |
|-----|----------|--------|
| `ucie2_fdi_link_fsm` | `rtl/ucie2_fdi_link_fsm.sv` | **No illegal FSM state** — `pl_state_sts` is always a legal `fdi_state_e` (the FLAGGED encoding, cross-check §C) given legal `lp_state_req`; `link_active ⇔ FDI_ACTIVE`; state only moves via `lp_linkerror` or a completed `pl_stallreq`/`lp_stallack` handshake; `pl_stallreq` only rises on a genuinely different request; the rx-active/wake/clk mirrors are exact |
| `pipe7_mac_ctrl_fsm` | `rtl/pipe7_mac_ctrl_fsm.sv` | **PIPE 7.1 §8.4.1 legality** — Rate/Width/RxWidth only ever change out of a cycle that was busy, with TxElecIdle asserted and PowerDown in P0/P1; PowerDown only moves out of an idle `REQ_POWER`; `done`/`req_error` mutually exclusive; `done ⇒ !busy`; `busy` only rises on `req_valid`; `PclkChangeAck` low unless `PCLK_IS_PHY_INPUT` and only after `PclkChangeOk`. Both PCLK parameterizations are proved at once |
| `pipe7_gearbox` | `rtl/pipe7_tx_framer_gb.sv` + `rtl/pipe7_rx_deframer_gb.sv` | **Gen5 gearbox sync legality** — framer never over-accepts (`pl_acc ≤ pl_cnt`) and its accumulator occupancy, re-derived from the observable interface, stays in `[0, ACC_W]` (no overflow, no dropped bits); deframer never reports an illegal `pl_cnt`, never passes a block with an illegal sync header upstream (`sync_error ⇒ pl_cnt == 0`), only errors from a locked state, always drops lock on an error and always gains it on a delivered block |

`make formal` is **additive and outside the gate** — it is never run by
`lint`/`pyuvm`/`fcov`/`uvm`/`trace-compare`/`coverage`, it reads no testbench, and
it writes only under `build/formal/`. It runs in the Railway container image
(the `Dockerfile` runtime stage carries yosys + sby + z3 + click). The matching
**post-gate** CI step for `uvm-verilator.yml` — placed after `trace-compare` and
its artifact upload so it can never perturb the byte-identical cross-check — is
written out in `docs/phase_f_env_enhancements.md` (increment 3) and still needs a
maintainer with `workflows` token scope to apply it. On a host without the formal
tools `make formal` prints a `[FORMAL] SKIP:` line and exits 0.

> `tools/formal_prep.py` writes a mechanically transformed **copy** of the RTL
> into `build/formal/src/` (the apt yosys 0.33 frontend cannot parse
> `import ucie2_pipe7_pkg::*;`, `return` inside a function, or an `int'()` cast).
> `rtl/` is never modified. The `.sby` engine is `smtbmc --unroll z3`: the default
> non-unrolled encoding is pathological for z3 4.8.12 and does not finish.

## Metrics + dashboard (post-gate)

**Additive and outside the gate.** Since 2026-12-03 this repo uses the shared
[dv-swarm-kit](https://github.com/markrthomas/dv-swarm-kit) collector + dashboard (the same look as every other
RTL/DV repo); what is specific to this repo is declarative in `metrics/metrics.json` plus a small
`metrics/collect_local.py`. Full reference: `metrics/README.md`.

| command | what |
|---|---|
| `make metrics` | run + measure `METRICS_FLOWS` (default `lint,pyuvm,uvm,trace-compare,fcov,coverage,formal`; `uvm` runs only where the image's `/opt/verilator/uvm` exists, i.e. Railway / the container, else NOT_RUN) and parse their banners into `metrics/metrics.db` |
| `make metrics METRICS_FLOWS=lint,pyuvm` | a subset |
| `make metrics METRICS_ARGS="--trigger ci --once-per-sha"` | idempotent: a clean tree whose sha + trigger is already collected runs nothing (the push-to-main auto-commit workflow uses this) |
| `make dashboard` | regenerate the self-contained `metrics/dashboard.html` |

The rules carried over unchanged:
- A tier is **PASS** only on its own pass banner (`[lint] RTL OK`, a cocotb `TESTS=.. PASS=.. FAIL=0` summary,
  `[COV] line=`, `[FORMAL] <job>: BMC depth N PASSED`, `trace_compare: OK`); a tier that cannot run here (tool
  absent, `[FORMAL] SKIP:`, missing trace pair) is **NOT_RUN, never FAIL**, and no number is invented for it.
- `uvm` is never rebuilt by `make metrics`: its verdict is read from the gate's own `dv/uvm/vlt/obj/run.log`.
- Signals: fcov bins / %, RTL line + branch %, per-job formal BMC depth, round-trip simulated cycles (read-only from
  `dv/pyuvm/build/bridge.trace`, only when `pyuvm` ran and passed here), trace-compare cycles; plus the kit's
  design (yosys generic synth, lint), compute (wall, core-s, peak RSS per tier) and AI-usage sections.
- **Regression flags are advisory**: printed, stored and badged; they never change an exit status.
- Every value is `measured`, `estimated` (modeled) or `not_attributable` (no data: the reason is recorded).

**History.** The 48 runs of the pre-kit store (`tools/metrics_collect.py`, schema `user_version = 2`) were
converted row by row into the kit schema (`metrics/legacy/convert_ucie2_v2.py`; the original store and its schema
are kept in `metrics/legacy/`). A parity run of both collectors on the same checkout (lint, pyuvm, fcov) gave
identical verdicts and the same 480 round-trip cycles. The old `--carry-forward` option (off by default) was not
carried over: a tier that did not run stays NOT_RUN.

## Bound assertions (SVA)

`dv/uvm/sv/ucie2_pipe7_sva.sv` is a logic-free checker module `bind`-ed onto every
`ucie2_pipe7_bridge` instance — **no RTL edits**. It asserts, per cycle:

| Assertion | Property |
|-----------|----------|
| `a_no_tx_while_elec_idle` | `tx_data_valid` is never high while `tx_elec_idle` is asserted (qualified `!busy`) |
| `a_lock_is_sticky` | `block_locked` never drops without `sync_error` |
| `a_no_sync_error_once_locked` | no `sync_error` in steady state once `block_locked` |
| `a_stallreq_held_until_ack` | `pl_stallreq` is held until `lp_stallack` (or `lp_linkerror`) |
| `a_state_change_handshaked` | `pl_state_sts` only changes via a completed stall handshake |
| `a_no_rx_overflow` | `rx_overflow` never asserts in the directed round-trip |

It rides the existing SV UVM flow: `make lint-uvm` elaborates it and the CI/Railway
`make uvm` (`--binary`) **checks** it — `dv/uvm/vlt/Makefile` passes `--assert` and
fails the run on any `[SVA]` line in `obj/run.log`. It is intentionally **not** in
`rtl/`, so the root `make lint`, `make pyuvm` and `make fcov` source lists (which
glob `rtl/*.sv`) and the byte-identical cross-check trace are unaffected.

## Toolchain policy

The reproducible environments
(`.devcontainer/`, `Dockerfile*`, CI) install apt `verilator`/`iverilog` for lint
and the PyUVM tier, and build a **UVM-capable Verilator ≥ 5.050 from source** for
the SV UVM `--binary` gate. Locally the Makefile takes `VERILATOR`/`IVERILOG`
overrides so it runs with whatever is on your PATH.

### Bootstrapping the toolchain — `make tools`

`make tools` checks every tier's tools and installs the **missing** ones (apt +
pip, mirroring the containers above). `make tools-check` is
the read-only form: it reports the same table and installs nothing, exiting
non-zero only if a **core** tool is absent (optional gaps are non-fatal), so it is
safe to run as a CI/audit gate. The logic lives in `tools/check_tools.sh` and, like
`make formal`, degrades gracefully — no `apt-get` on PATH → it prints the packages
to install by hand rather than failing hard.

| Tier | Needed by | Tools | Source |
|------|-----------|-------|--------|
| **core** | `make lint` / `pyuvm` / `fcov` | `git make g++ python3 pip verilator iverilog`, py `cocotb` `pyuvm` | apt + pip |
| **formal** | `make formal` (post-gate) | `yosys` `z3` `sby` | apt + pip `click` + [YosysHQ/sby](https://github.com/YosysHQ/sby) source |
| **waves** | `make wave*` (off-gate) | `gtkwave` | apt |
| **heavy** | `make uvm` `--binary` (CI/Railway) | UVM-capable Verilator ≥ 5.050 + bundled `UVM_HOME` | from source (**opt-in**) |

```bash
make tools                 # install everything missing in the light tiers (apt + pip)
make tools-check           # report only; non-zero exit if a CORE tool is missing
make tools TOOLS_HEAVY=1   # ALSO build Verilator >=5.050 from source into ~/verilator
```

The heavy from-source Verilator is a multi-minute, several-hundred-MB build needed
only for the CI/Railway `make uvm` gate — the local host lint/elaborates the SV UVM
env instead (`make lint-uvm`) — so it is **opt-in** (`TOOLS_HEAVY=1`); otherwise it
is reported with the exact build command. apt installs use `sudo` when not root;
pip uses `--break-system-packages` (Debian/Ubuntu PEP-668), matching CI. The
committed containers (`Dockerfile`, `Dockerfile.dev`) remain the authoritative
build recipe — `make tools` is a convenience that tracks them for a bare host.

## Codespaces

`.devcontainer/devcontainer.json` builds `Dockerfile.dev` (apt tools + a
cocotb 1.x venv) and, on create, runs `make lint`. Run the PyUVM tier in the
Codespace with `make pyuvm` (the image ships a cocotb/Verilator combo that works
together — apt Verilator is 5.020, so cocotb is pinned to 1.x). Enable
**prebuilds** in the repo's Settings → Codespaces so a new Codespace starts with
the image and caches warm.

## Railway

The `ucie2-pipe7-bridge` Railway service (defined in dv-swarm-kit's `.railway/railway.ts`) runs the batch job (no listening port).
See `.railway/README.md`.

## Run `make uvm` remotely (offload the heavy build)

The local box OOMs the `--binary` UVM build, so `make uvm-remote` runs it on a
cloud runner from your laptop, streams it live, and lets you attach a controlling
terminal on demand. **Same verbs for both backends**, picked by `RUNNER`:

```bash
APPLY=1 make uvm-remote                    # Railway (default)
APPLY=1 make uvm-remote RUNNER=codespace   # GitHub Codespaces
make uvm-attach        RUNNER=…            # terminal in the running job
make uvm-remote-logs   RUNNER=…            # re-stream the run
make uvm-remote-status RUNNER=…            # runner + run-session status
APPLY=1 make uvm-remote-down RUNNER=…      # tear down / stop billing
```

`uvm-remote` and `uvm-remote-down` are **dry-run by default** (print the exact
cloud commands, provision nothing); `APPLY=1` executes. Ctrl-C on a stream stops
*viewing only* — the job keeps running; reattach with `uvm-remote-logs`/`uvm-attach`.

- **`RUNNER=railway`** (`docker/remote.sh`) — deploys your **current local tree**
  (uncommitted edits included) to the prod image, which already has the UVM
  Verilator; sets `KEEP_ALIVE=1` so the container holds open after the gate for
  attach. Size the instance ~8 GB (a ~6 GB preflight floor fails fast below it).
  `RAILWAY_SVC=` overrides the service.
- **`RUNNER=codespace`** (`docker/codespace.sh`) — a Codespace is a git clone, so
  it runs **`CS_BRANCH`** (default `main`) — commit + push first. The devcontainer
  ships only apt Verilator 5.020, so the first run **bootstraps** the from-source
  UVM Verilator (`make tools TOOLS_HEAVY=1`, ~10 min, cached after) and runs
  `make uvm` in a detached `tmux` session that survives disconnects. Defaults to a
  16 GB `standardLinux32gb` machine; `CS_REPO`/`CS_BRANCH`/`CS_MACHINE`/`CS_NAME`
  override.

## Shelling into a running container

`make shell` opens an interactive terminal into a **running** container, wherever it
lives — a local Docker/podman container, the GitHub Codespace/devcontainer, or a
Railway deployment. It auto-detects the context (railway → docker → the current
environment); override it explicitly:

```bash
make shell                              # auto-detect
make shell SHELL_ARGS="docker <name>"   # docker exec -it into a running container
make shell SHELL_ARGS="railway <svc>"   # railway ssh into a deployment
make shell SHELL_ARGS="local"           # a shell in the current environment
make uvm-shell                          # run the UVM image locally and drop into bash
```

- **Codespaces / devcontainer** — you already have a terminal; inside it `make shell`
  resolves to `local` (a login shell in the container). `docker/shell.sh` also works
  to hop into any *other* running container (e.g. a swarm worker) via `docker exec`.
- **Local Docker** — `make uvm-shell` runs the image with the `shell` argument, which
  `docker/entrypoint.sh` turns into an interactive `bash -l` (with `VERILATOR`/
  `UVM_HOME` already set). `make shell SHELL_ARGS="docker <name>"` attaches to one
  that is already running.
- **Railway** — the gate is a run-to-completion batch job, so there is normally no
  container to attach to. Deploy with **`KEEP_ALIVE=1`** (run the gate, then hold the
  container open) or **`DEBUG_SHELL=1`** (skip the gate, hold a shell open) — both are
  `railway.ts` variables read by the entrypoint — then `make shell SHELL_ARGS=railway`
  (i.e. `railway ssh`) connects. Set the variable in the Railway dashboard or with
  `railway variables set KEEP_ALIVE=1`.

This is an off-gate convenience (logic in `docker/shell.sh` + `docker/entrypoint.sh`);
nothing in `lint`/`pyuvm`/`fcov`/`uvm`/`trace-compare` depends on it.
