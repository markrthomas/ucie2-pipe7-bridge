# PLAN.md — UCIe 2.0 ↔ PCIe PIPE 7.1 bridge

Development plan for a ground-up RTL bridge that adapts a **UCIe 2.0** die-to-die
controller interface to a **PCIe PIPE 7.1** MAC-facing interface, verified by two
independently-authored, cycle-accurate testbenches (PyUVM and SystemVerilog
UVM-on-Verilator).

Status legend: `[ ]` open · `[~]` in progress · `[x]` done. Execute as a
**numbered closure plan, one item per commit**. Nothing is built yet — this file
and `CLAUDE.md` are the first deliverable.

---

## 1. Purpose

Expose a PCIe controller's PIPE 7.1 MAC port across a UCIe 2.0 link: the bridge
presents a UCIe 2.0 controller-facing interface on one side and drives a PIPE 7.1
MAC-facing interface on the other, so PCIe transaction/data-link traffic tunnels
over the UCIe die-to-die interconnect.

This is a **successor to `~/proj/ucie_rdi_to_pcie6_pipe7`** (UCIe 1.0 RDI → PCIe
6.x / PIPE 7.1). That repo is the RTL/TB **starting point** to mine for reusable
blocks (framer/deframer gearbox, CDC elastic buffer, msgbus master, regfile,
PIPE datapath, the PyUVM env). This project moves the source side to **UCIe 2.0**
and re-does the environment per the constraints below.

## 2. Scope decisions — LOCKED (do not re-litigate)

Decided 2026-08-31. Item 0 (spec cross-check) verifies signal/encoding detail but
does **not** reopen these:

- **UCIe side:** UCIe 2.0, **FDI (Flit-Aware Die-to-Die Interface)**
  controller-facing. This is the interface between the Protocol Layer and the D2D
  Adapter — the bridge sits on the flit-aware boundary and maps protocol flits to
  and from the PIPE side. **This differs from the predecessor**, which used the
  lower **RDI** (raw) interface — so RDI ingress/egress is re-derived as FDI flit
  transmit/receive with FDI-native flow control and state-machine handshakes, not
  ported verbatim. See §3.
- **PIPE side:** PIPE 7.1 **MAC-facing** — drive MAC-owned signals, react to
  PHY-owned ones. No PHY internals (SerDes, CDR, elec-idle detect, PAM4 precode).
- **PCIe rate coverage:** Gen5 (32 GT/s, 128b/130b) **and Gen6 (64 GT/s, PAM4
  FLIT)** — both in scope. No legacy Gen1–4.
- **Config/status:** register file reachable over the UCIe 2.0 management/sideband
  transport (§3), with a bus-master + regfile loop as in the predecessor.
- **Microarchitecture:** "most logical path" is the maintainer's call per block —
  the plan fixes the boundaries and the flit/PIPE contract; internal structure is
  chosen for clarity + a clean cycle-accurate model, not dictated here.

## 3. What changes vs the UCIe-1.0-RDI predecessor

UCIe 2.0 (Aug 2024) is a superset of 1.0, and this bridge uses **FDI** where the
predecessor used RDI. The load-bearing deltas for a MAC-bridge of this shape — to
be **verified, not assumed**, in Item 0:

- **FDI vs RDI:** the controller side is flit-aware — protocol flits with FDI
  valid/credit flow control and the FDI state-machine handshake (lp_state_req /
  pl_state_sts, stallreq/ack, plit/flit framing), rather than RDI's raw
  byte-stream + rdi credit interface. Predecessor RDI blocks are a structural
  reference, not a drop-in.

- **Manageability / sideband:** UCIe 2.0 standardizes a management transport and
  register access over sideband. The bridge's config/status loop should map onto
  this rather than the ad-hoc 1.0 msgbus, if in scope.
- **Runtime health / monitoring** hooks (register-visible).
- **Module widths / multi-module** framing considerations (x8/x16).
- Everything the predecessor already froze that is **unchanged** in 2.0 is carried
  over as-is and simply re-cited to the 2.0 spec section.

Item 0 produces `docs/ucie2_pipe71_spec_crosscheck.md` — an errata/cross-check
sheet against the controlled specs, exactly as the predecessor did for PIPE 7.1
(`docs/pipe71_spec_crosscheck.md`). **No encoding in `rtl/*_pkg.sv` is frozen
until Item 0 signs off on it.**

## 4. Environment constraints (from STARTING_PLAN — binding)

1. **RTL** lives in `rtl/` (SystemVerilog).
2. **`dv/`** carries **two** testbenches that must **match and track on a
   cycle-accurate basis**:
   - `dv/pyuvm/` — PyUVM-on-cocotb (runs under apt/system Verilator).
   - `dv/uvm/` — SystemVerilog UVM under **latest UVM-capable Verilator**
     (built from source, `--binary`).
3. Toolchain is apt `verilator` + `iverilog` for local
   lint, and a **from-source Verilator ≥ 5.050** for the UVM `--binary` flow
   (modeled on `~/proj/IP-axi-to-2apbs`).
4. **Railway container:** a `Dockerfile` + `.railway/railway.ts` (IaC) that runs
   the full DV gate as a run-to-completion batch job (no listening port).
5. **GitHub origin** `git@github.com:markrthomas/ucie2-pipe7-bridge.git` with a
   **Codespaces devcontainer + prebuild** config carrying all tools.
6. **This local host only lint-checks the UVM code** — no full UVM compile/run
   here (the `--binary` build OOMs an ~8 GB box). Full compile+run happens in
   **CI and the Railway container**. The PyUVM flow *does* run locally.
7. Env template is `~/proj/IP-axi-to-2apbs` (devcontainer, Dockerfiles, Railway
   IaC, entrypoint, report generator, CI workflows).

## 5. Cycle-accurate cross-check strategy

The two TBs "match on a cycle-accurate basis" via a **shared contract**, not by
comparing two hand-written checkers:

- **Shared golden model** in `dv/common/models/` (Python for PyUVM; the SV UVM
  env consumes the same vectors). One reference implementation of framing,
  credit FC, and datapath timing.
- **Shared stimulus vectors** in `dv/common/vectors/` — the identical driven
  sequence feeds both TBs. The **default round-trip test is seeded-random with
  adjustable length**: `gen_vectors.py` writes one `.vec` (profile `random`, fixed
  seed for reproducibility) that both TBs read (PyUVM `read_vec`, SV `$readmemh`);
  `make pyuvm LEN=<n> SEED=<s> PROFILE=random|ramp` selects it, `RUN_PCLK`
  auto-scales. Both FDI drivers honor `pl_trdy` flow control so any length
  round-trips without dropping flits. `PROFILE=ramp` restores the directed ramp.
- **Per-cycle trace format:** both TBs emit a canonical cycle-by-cycle trace of
  the DUT's observable interface (RDI + PIPE signals, one line per PCLK) to a
  `*.trace` file. A `tools/trace_compare.py` diffs the PyUVM trace against the
  UVM trace and fails on the first divergent cycle. This is the literal
  "cycle-accurate tracking" gate.
- Both TBs additionally self-check against the shared golden model (so a
  common-mode bug in one TB cannot hide).

## 6. Proposed layout

```
rtl/                      SystemVerilog RTL: bridge top + submodules + *_pkg.sv
dv/
  common/models/          shared golden reference model (framing, FC, datapath)
  common/vectors/         shared stimulus vectors (feed both TBs)
  pyuvm/                  PyUVM-on-cocotb TB (apt Verilator; local + CI)
  uvm/
    sv/                   SV UVM env, Cookbook-style one-class-per-file:
                          {fdi_agent,pipe_agent,env,test}/ + if + sva + pkg + tb
    vlt/                  Verilator 5.050 --binary flow (lint local; run CI/Railway)
    vcs/                  optional VCS/Xcelium mirror (authored, not run here)
    eda_playground/       generated paste-ready bundle (make eda-playground)
docs/                     spec cross-check, verification plan, architecture
tools/                    trace_compare.py, gen_report.py, lint wrappers
.devcontainer/            devcontainer.json + Dockerfile (Codespaces)
.github/workflows/        lint, pyuvm, uvm-verilator, docker, railway
.railway/railway.ts       Railway IaC (batch job)
Dockerfile[.dev|.ci]      container images
Makefile                  single entry point for every flow
```

## 7. Phased work items

### Phase A — foundation
- [x] **0. Spec cross-check — DONE 2026-08-31.** `docs/ucie2_pipe71_spec_crosscheck.md`
  reconciles UCIe 2.0 FDI (public research: uciedigital + D2D deep-dive) + PIPE 7.1
  (reused from predecessor, Intel Ref 643108) + PCIe 6.x. FDI signal list, PIPE
  encodings, msgbus/register map, and Gen5 framing are **frozen** in
  `rtl/ucie2_pipe7_pkg.sv` (every literal cited or `// FLAGGED`); the boundary
  (shell + SV UVM if/tb/smoke + PyUVM smoke + trace columns) matches. FDI transfer
  = 128b, mapping 1:1 onto the internal `{is_os,data128}` block. 4 FLAGGED items
  (fdi_state encoding, is_os derivation, pl_flit_cancel, UCIe-2.0 mgmt mapping).
- [x] **1. Repo scaffold + env — DONE.** `Makefile`, `.devcontainer/` + Codespaces
  prebuild, `Dockerfile`/`Dockerfile.dev`, `.railway/railway.ts`,
  `docker/entrypoint.sh`, CI workflows (lint + uvm-verilator + cross-check).
- [x] **2. `rtl/` package + top-level shell — DONE** (superseded by Item 0 freeze
  + Phase B top).

### Phase B — datapath cores (FDI-native; mine predecessor blocks where shape matches)
All delivered 2026-08-31 (commits B1–B4). Datapath blocks are drop-in from the
predecessor (only the FDI front-end + top are new).
- [x] **3. FDI TX/RX + link state-machine handshake** — `ucie2_fdi_ingress`/
  `egress` (128b transfer = 1 block) + `ucie2_fdi_link_fsm` (minimal-functional:
  lp_state_req/pl_state_sts stall handshake, rx_active/clk/wake, gates on ACTIVE).
- [x] **4. FDI-clock ↔ PCLK CDC elastic buffer** — `pipe7_cdc_elastic_buf` (reused).
- [x] **5. Gen5 128b/130b framer/deframer (gearbox) + burst FIFO** — reused.
- [x] **6. Gen6 PAM4 raw-wide datapath** — `pipe7_gen6_datapath` (reused; Gen6 TX
  drive path unexercised, mirrors predecessor — FLAGGED follow-up).
- [x] **7. Rate-aware mux + PIPE MAC control FSM** — reused.
- [x] **8. Config/status: msgbus master + register file** — reused; driven via the
  new management ports.
- [x] **9. Integrated bridge top + management ports** — `ucie2_pipe7_bridge`
  composed; controller-side control/msgbus req + status outputs added. Bound SVA
  landed in Phase F increment 1: `dv/uvm/sv/ucie2_pipe7_sva.sv` binds a
  logic-free checker onto the bridge boundary (TxDataValid vs TxElecIdle, block
  lock / `sync_error`, the `pl_stallreq` handshake, `rx_overflow`). It is
  elaborated by `make lint-uvm` and *checked* by the `--binary` `make uvm` run
  (`--assert`); it is deliberately outside `rtl/`, so `make lint`/`pyuvm`/`fcov`
  and the byte-identical trace are untouched.
- [x] **B4. Prove data flows** — directed Gen5 FDI round-trip in BOTH TBs (PHY
  loopback, N=8 flits): PyUVM checks recovered==driven **and** TxData vs
  `framing_model` bit-exact; SV UVM self-checks recovered==driven; both emit the
  cycle-accurate trace for `trace_compare`.

### Phase C — DV tier 1: PyUVM (runs here)
- [x] **10. Shared golden model + vector generator** — `dv/common/models/`
  (`framing_model`, `fdi_model`, `ctrl_plane_model`) + `dv/common/vectors/gen_vectors.py`
  emitting a `$readmemh`-compatible `.vec` both TBs load. `ramp` profile reproduces the
  B4 directed sequence bit-exactly; `random` is seeded/reproducible. Committed
  `fdi_flits_ramp8.vec` (directed 8-flit).
- [x] **11. PyUVM env**: `dv/pyuvm/{agents/fdi_agent,seq_lib/fdi_seq_lib,env}.py`
  — FDI agent (driver + RX monitor), PIPE TX monitor, and a three-way `BridgeScoreboard`
  (round-trip identity + framer-vs-model + deframe-vs-DUT, plus sync_error/lock
  invariants). `test_roundtrip` rebuilt on the env, drives the shared `.vec`, emits the
  canonical per-cycle trace **byte-identical** to the prior producer (verified — so the
  CI cross-check is unaffected). `make pyuvm` green (3-way agreement).
- [x] **12. Functional coverage** cross-check — `dv/common/models/coverage_model.py`
  (16 CoverPoints / 39 bins over control, msgbus, datapath, FDI flow) scored by
  `cocotb_coverage`; `dv/pyuvm/test_fcov.py` drives the control sweep + msgbus sweep
  (with an inline P2M sideband responder) + Gen5 FDI round-trip to an honest 100% of
  the loopback-reachable set. `make fcov` runs on Icarus in CI (independent engine);
  verified locally under Verilator (39/39 = 100%). The two error bins (sync_error=1,
  rx_overflow=1) need an RX-inject wrapper — FLAGGED for Phase F.

### Phase D — DV tier 2: SystemVerilog UVM-on-Verilator
- [x] **13. Shared SV UVM env** (`dv/uvm/sv`): interfaces, agents, seq_lib,
  scoreboard, per-cycle trace emitter mirroring the PyUVM format. Laid out
  UVM-Cookbook style (one class per file under `{fdi_agent,pipe_agent,env,test}/`,
  a single `` `include ``-driven package); a generated EDA Playground bundle lives
  in `dv/uvm/eda_playground/` (`make eda-playground`). See Phase G increment 5.
- [x] **14. Verilator `--binary` flow** (`dv/uvm/vlt`): `make lint-uvm`
  runs **locally**; full `make uvm` build+run runs in **CI + Railway** only.
- [x] **15. `trace_compare.py` gate**: PyUVM trace ≡ UVM trace, cycle-exact
  (`make trace-compare`).
- [~] **16. VCS/Xcelium mirror** (`dv/uvm/vcs`): authored + review-validated, not
  run here — actual run tracked as **Phase J item J6**.

### Phase E — containerization + CI + reporting
- [x] **17. Railway image + IaC**: entrypoint runs the full gate (`make uvm`);
  `railway config plan/apply` documented (`.railway/`). See also the laptop-driven
  `make uvm-remote` (Railway/Codespaces) runners.
- [x] **18. CI**: lint job (apt Verilator) + pyuvm job + uvm-verilator job
  (source-built 5.050, cached) + docker image + trace-compare gate.
- [x] **19. Codespaces prebuild** validated end-to-end (`make lint`, `make pyuvm`,
  `make lint-uvm`).
- [x] **20. Metrics report** — **superseded** by the Phase F4 committed metrics
  store + offline dashboard (`make metrics` / `make dashboard`), which replaced the
  planned `tools/gen_report.py → report/`.

### Phase F — hardening
- [x] **F2. RTL line coverage (advisory)** — `make coverage` re-runs the directed
  FDI round-trip in a **separate** Verilator `--coverage-line` build
  (`dv/pyuvm/cov_build`, enabled only by `RTL_COVERAGE=1`) and scores it with
  `tools/coverage_report.py`, which merges per-instance points by `(file, line)`,
  counts **rtl/ only**, and prints `[COV] line=NN.N%` plus a per-file table into
  `build/coverage/`. Measured baseline: **63.3 % (38/60 RTL lines)** — the gaps
  are the msgbus master and the PIPE MAC control FSM, which the loopback
  round-trip does not exercise (the `fcov` tier does). The floor is **advisory**
  (report only); once the baseline is agreed, enforce it with
  `make coverage COV_MIN=NN` and add `COV_MIN` to the CI step. Additive and
  outside the gate: it runs as a post-gate step in `uvm-verilator.yml` (after
  `trace-compare`, `continue-on-error`), never inside a timed DV run.
- [x] **F3. Formal (SymbiYosys BMC)** — `make formal` runs three **bounded** model
  checks over apt `yosys` + SymbiYosys (YosysHQ/sby) + `z3`:
  `ucie2_fdi_link_fsm` (**no illegal FSM state** — `pl_state_sts` is always a legal
  `fdi_state_e`, the FLAGGED encoding of cross-check §C; plus stall-handshake
  well-formedness), `pipe7_mac_ctrl_fsm` (**PIPE 7.1 §8.4.1 rate/width legality** —
  Rate/Width only move out of a busy, TxElecIdle-asserted, P0/P1 cycle; both PCLK
  parameterizations at once), and `pipe7_gearbox` (**Gen5 128b/130b gearbox sync
  legality** — framer accumulator never overflows or underflows, deframer never
  passes an illegally-framed block upstream). Measured:
  `[FORMAL] pipe7_gearbox: BMC depth 12 PASSED`,
  `[FORMAL] pipe7_mac_ctrl_fsm: BMC depth 24 PASSED`,
  `[FORMAL] ucie2_fdi_link_fsm: BMC depth 24 PASSED` (~25 s total).
  Properties live in `formal/*_formal.sv` **boundary** wrappers — no RTL edits, no
  hierarchical references. **Bounded, not an unbounded proof.** Additive and
  outside the gate: a post-gate step in `uvm-verilator.yml` after `trace-compare`,
  also present in the Railway image; skips with exit 0 where `sby` is absent.
- [x] **F4. Metrics + dashboard** — `make metrics` appends **one row** per
  invocation to the committed SQLite store `metrics/metrics.db`
  (`metrics/schema.sql`): ISO-8601 UTC timestamp, git short-sha/branch/dirty, env,
  and per tier (`lint`, `pyuvm`, `fcov`, `uvm`, `trace-compare`, `coverage`,
  `formal`) its status, duration and headline number. `make dashboard` regenerates
  `metrics/dashboard.html` — **one self-contained file**, inlined CSS + hand-drawn
  inline-SVG sparklines, **no CDN/JS/external fetch**, opens offline. Stdlib
  Python only (`sqlite3` module, no CLI, no pip). It **parses the existing tier
  banners** (`[lint] RTL OK`, the cocotb PASS summary, `[FCOV] bins=…`,
  `[COV] line=…`, `[FORMAL] … PASSED`) after invoking the targets unmodified, or
  reads the log the gate already wrote (`dv/uvm/vlt/obj/run.log` for `uvm`).
  **Measured vs estimated never conflated:** every tier carries its own
  `*_source` (`measured` / `estimated` / `none`); a tier that could not run is
  `not-run` with no invented number — never `fail` — and carry-forward
  (`METRICS_ARGS=--carry-forward`) is off by default and tags what it copies
  `estimated`. Seed row measured on the swarm host:
  `lint=pass pyuvm=pass fcov=pass(39/39) coverage=pass(63.3%) formal=pass(3/3)`,
  `uvm`/`trace-compare` = `not-run` (they need the from-source UVM Verilator;
  CI/Railway measure them). Additive and outside the gate; the CI step is
  post-gate and `continue-on-error`, uploading `dashboard.html` as an artifact.
- [x] **G1. Metrics: capture more + trends + regression flags**
  (`docs/phase_g_env_enhancements.md` increment 1) — schema
  **`user_version = 1 → 2`** with a forward migration `make metrics` applies in
  place (`ALTER TABLE runs ADD COLUMN`, then the `CREATE … IF NOT EXISTS`
  script): `[METRICS] schema migrated v1 -> v2: +10 column(s), 1 existing row(s)
  preserved`. Four new signals, **each with its own `*_source`** — coverage
  **branch %** (new `[COV] branch=NN.N%` banner from `tools/coverage_report.py`,
  reported alongside and never folded into the gated `line=`), **per-job formal
  BMC depth** (`formal_depth_max` + the `formal_jobs` side table, from the
  existing `[FORMAL] <job>: BMC depth N PASSED` lines), the round-trip **sim
  cycle count** (counted read-only from the trace the `pyuvm` tier wrote — the
  emitter and its fixed schedule are untouched), and the collect run's **peak
  RSS** (`resource.getrusage`; wall time stays `total_secs`). **Trends:** the
  dashboard plots the latest row's **branch only**, **measured points only** (a
  carried-forward value leaves a gap, never a fake point), as ten hand-drawn
  inline-SVG sparklines — still no chart library and no CDN. **Regression flags:**
  each measured signal is compared with the newest prior row on that branch which
  measured the *same* signal — pass→fail, a coverage/depth/cycle drop, or a
  runtime that both at least doubled and grew ≥ 5 s — surfaced as
  `[METRICS] regressions: N` plus a dashboard badge. **Advisory: it never reds
  `make metrics`/`make dashboard` or any gate**, and a pre-v2 row shows `—`, not
  a fabricated `0`. Measured on the swarm host: `[COV] branch=75.6% (34/45)`,
  `formal-depth<=24 (3 job(s))`, `roundtrip-cycles=200`, `peak-rss=132MiB`.
- [x] **G2. Metrics: auto-commit rows from CI + richer dashboard UX**
  (`docs/phase_g_env_enhancements.md` increment 2) — **`--once-per-sha`** makes
  `make metrics` idempotent: on a **clean** tree whose `(git_sha, env)` already
  has a row it runs nothing, appends nothing and exits 0
  (`[METRICS] up to date: …`), checked *before* any tier starts. A row collected
  from a dirty tree never counts as that commit's measurement. That is what makes
  the collector safe to drive from CI and commit back; the matching **separate**
  `metrics-autocommit.yml` workflow (push to **`main` only**, no `pull_request`
  trigger, its own `continue-on-error` job, `concurrency`-serialized,
  `contents: write`, commit message carries `[skip ci]`) is authored in
  `docs/phase_g_env_enhancements.md` for a maintainer with `workflows` token
  scope to apply. It carries only the light toolchain, so `uvm`/`trace-compare`
  are recorded **`not-run`, never `fail`**, and `--carry-forward` is not used.
  **Dashboard UX:** a filterable/sortable run history (free text + branch/env/
  measured-only, click-to-sort on every column via a per-cell `data-v` sort key,
  so a never-measured `—` sorts as empty and not as `0`), one `<details>`
  drill-down per tier with its own signals and `*_source` (including the per-job
  formal BMC depths), and `git_sha` → commit links resolved once at generation
  time from `git remote get-url origin`. Still **one self-contained file**: CSS,
  a dependency-free ES5 `<script>` and the SVG sparklines are all inlined, and
  `external_refs()` re-verifies on every run that nothing would load an external
  asset — `[DASH] … 0 external resource ref(s)`. With JavaScript off the table
  and drill-downs still render. Measured vs estimated stays visually distinct
  (`*`, `est` badge, own colour); `—` is never back-filled. Additive and
  post-gate; nothing in the gate reads or runs any of it.
- [x] **G3. Waves: FST generation + GTKWave flow**
  (`docs/phase_g_env_enhancements.md` increment 3) — `make waves [TEST=<name>]`
  dumps the PyUVM round-trip to `build/waves/test_<TEST>.fst` with Verilator's
  own FST writer; `make wave` also opens it in **apt GTKWave** with
  `dv/waves/<TEST>.gtkw`, falling back to the curated `dv/waves/default.gtkw`
  (50 net paths, grouped FDI in → link FSM → ingress → Gen5 framer → PIPE TX →
  loopback → PIPE RX → deframer → egress → FDI out, plus MAC control + status).
  Dumping is compiled in **only** by the `ifeq ($(WAVES),1)` block in
  `dv/pyuvm/Makefile` (`-DWAVES --trace-fst --trace-structs` in `COMPILE_ARGS`,
  `--trace --trace-file` in `SIM_ARGS`, its own `wave_build/` dir), which only
  those targets set — the gate still builds with `VM_TRACE=0`, writes no dump,
  needs no GTKWave and emits a byte-identical per-cycle trace. This increment
  also **removed a pre-existing wave leak**: `--trace` sat in the unconditional
  `EXTRA_ARGS`, which cocotb appends to the run command as well, so the gate had
  been writing a ~170 KB `dv/pyuvm/dump.vcd` on every run. `make wave-check`
  (`tools/wave_check.py`, stdlib) is the dev-only drift-guard: it reads the real
  dump hierarchy with GTKWave's `fst2vcd` and fails naming `file:line` for any
  dead net path or moved bit range, and **skips with exit 0** where `fst2vcd` is
  absent. Layouts are committed, dumps are git-ignored. apt `gtkwave` added to
  `Dockerfile.dev` (the `.devcontainer` image) and the root `Dockerfile`.
  `make waves-uvm` is deferred (no UVM-capable Verilator
  on this host or the light CI job, so it could not be built or proven).
- [x] **G4. Waves: self-contained browser viewer** — **closes Phase G**
  (`docs/phase_g_env_enhancements.md` increment 4) — `make wave-web
  [TEST=<name>]` bundles **the same `-DWAVES` dump G3 already writes** plus the
  vendored viewer `dv/waves/viewer/wave_viewer.html` into ONE openable
  `build/waves/test_<TEST>.html`, so a waveform can be read in a
  Codespace/browser with no desktop app and no X11. Strictly self-contained:
  CSS + JS inline, the waveform carried as base64 VCD, **no CDN, no stylesheet
  link, no external script, no web font, no image, no async request** — and
  `tools/wave_web.py` re-scans the file it just wrote with the same external-
  resource scanner `make dashboard` uses, printing the count and **failing** if
  it is non-zero. Honest scope: this is a **small hand-written VCD viewer**
  (signal tree + filter, canvas waves, buses as hexagons, x/z highlighted,
  zoom/pan/fit, cursor + marker with Δ, value-at-cursor, hex/bin/udec), **not**
  a vendored Surfer WASM build — a reviewable few hundred lines of ES5 beats a
  multi-megabyte binary blob, and it is not a GTKWave replacement. There is
  **no second dump path**: the FST is converted to VCD once at bundle time by
  apt GTKWave's `fst2vcd` (already a G3 dependency), the default view is read
  from the same `dv/waves/*.gtkw` layout `make wave-check` validates, and
  nothing in the gate compiles, runs or reads any of it. Bundles are
  git-ignored; the template is committed.
- [x] **21+. Coverage closure, randomized waveform suite, error-path directed
  tests, overflow/accumulator guards, deeper/unbounded formal (k-induction on the
  gearbox).** Committed scope landed in **Phase I** (items I5/I7): coverage closure
  (`make fcov` honest 100%), seeded CRV, error-path directed tests, and
  overflow/accumulator guards. Deeper/unbounded formal (k-induction) remains an
  uncommitted stretch beyond the current bounded BMC — tracked as **Phase J item J9**.

### Phase H — back-to-back (B2B) two-bridge integration

Two `ucie2_pipe7_bridge` instances wired together so a payload traverses a full
protocol hop through a real seam instead of the single-bridge PHY self-loopback.
A thin wrapper top in `dv/harness/` performs the join (cocotb requires one
TOPLEVEL); the wrappers are **harness only — not in `rtl/`**, so `make lint` and
the single-bridge source lists are untouched, and the SAME wrappers are reused by
both DV tiers. Both tiers read the shared stimulus vectors, so `LEN`/`SEED`/
`PROFILE` apply unchanged: `+VEC` (flits) for the UCIe config; a `+VEC_WORDS`
framed PIPE word stream (emitted by `gen_vectors.py --words-out` from the shared
`framing_model`) for the PCIe config, since the SV side has no framer. Each tier
is scoreboard-gated; a **byte-identical PyUVM↔SV-UVM per-cycle trace gate** for
these configs is deferred (H3).

- [x] **H1. B2B config — join at PCIe (external UCIe).**
  `dv/harness/b2b_ucie_pcie_ucie.sv` + `dv/pyuvm/test_b2b_ucie.py`, `make b2b-ucie`:
  UCIe → [bridge A] → PCIe ══ PCIe → [bridge B] → UCIe. An FDI flit driven into A
  is framed, crosses a real PIPE link (A.tx_data → B.rx_data), and is recovered by
  B as an FDI flit. Bridge A's FDI link is TB-controlled (proven driver bring-up);
  bridge B's is brought to ACTIVE internally. Scoreboard: recovered==driven +
  middle PIPE stream == independent framer + B reaches lock, no sync_error.
  Unidirectional (A→B). Verified LEN=8/32/64, `PROFILE=ramp`.
- [x] **H2. B2B config — join at FDI (external PCIe), the RX-inject path (§2).**
  `dv/harness/b2b_pcie_ucie_pcie.sv` + `dv/pyuvm/test_b2b_pcie.py`, `make b2b-pcie`:
  PCIe → [bridge A] → UCIe ══ UCIe → [bridge B] → PCIe. A legal, block-aligned
  PIPE word stream (the Python framer's own output) is injected into A.rx_data,
  deframed across the FDI seam (A.pl_data → B.lp_data), and re-framed by B onto
  B.tx_data. Both bridges' FDI links self-bring-up to ACTIVE. Scoreboard: flits
  recovered at the UCIe seam == driven + an independent deframe of B's own PCIe
  output == driven (true PCIe→PCIe) + legal sync headers + A locks, no sync_error.
  This closes the "overflow/rx-inject wrapper" flagged in §2 for the read path.
  Unidirectional (A→B). Verified LEN=8/32/64, `PROFILE=ramp`.
- [x] **H1b / H2b. SV UVM tier for both B2B configs** — `dv/uvm/sv/b2b/`
  (Cookbook one-class-per-file: interface, driver, monitors, scoreboard, test,
  package, top per config), a second independent implementation reusing the same
  `dv/harness/` wrappers. `make lint-b2b-uvm` elaborates both locally (RAM-safe);
  `make uvm-b2b` does the full `--binary` build+run in CI/Railway (gated in
  `uvm-verilator.yml`). No bound SVA here (it binds by module name to every bridge
  and could false-fire on the idle-ended instances). The UCIe config reuses the
  generic FDI stimulus classes ($readmemh `+VEC`); the PCIe config's driver
  replays the shared `+VEC_WORDS` framed stream. Scoreboard-gated.
- [x] **H3a. Full-duplex (bidirectional) B2B, PyUVM tier** — new full-duplex
  wrapper tops (`dv/harness/b2b_*_fd.sv`, kept separate so the unidirectional
  wrappers + SV UVM tbs are untouched) + tests (`dv/pyuvm/test_b2b_*_fd.py`),
  `make b2b-ucie-fd` / `b2b-pcie-fd` (folded into `make b2b`). Both directions
  drive the shared vector at once and both recovered streams must match, both
  bridges locked, no sync_error. Verified LEN=8/32.
- [x] **H3b.** full-duplex in the SV UVM tier, credit-based FDI-seam
  flow control for long bursts, and a **byte-identical PyUVM↔SV-UVM per-cycle
  trace cross-check** for the B2B configs. Done as **Phase I item I8** (the
  credit seam proved unnecessary — see I8d).

### Phase I — design completion (spec-fidelity + verification depth)

Phases A–H delivered a complete, green environment and a Gen5 datapath verified by
two cycle-accurate TBs + B2B integration. Phase I closes the remaining
**design-correctness** gaps. Detail: **`docs/phase_i_design_completion.md`**; live
work queue + AI handoff: **`docs/AI_RESTART.md`**. Every item keeps the green gate
green and the byte-identical trace intact (un-FLAG a spec row only alongside the
RTL change that resolves it). Subsumes items **G21+** and **H3b**.

**Phase I is COMPLETE (I1–I9 all landed).** All four FLAGGED contract items are
resolved and `rtl/ucie2_pipe7_pkg.sv` stays frozen. The remaining
explicitly-deferred future increments (cold multi-phase link training, B2B
`is_os` wiring, deeper/unbounded formal, and the rest) are now tracked as
**Phase J** below and detailed in **`docs/phase_j_future_increments.md`**.

- [x] **I9. Housekeeping** — sync Phase D/E checkboxes + README status to reality
  (this plan PR).
- [x] **I1. FDI link-state FSM + `fdi_state_e` encoding** — DONE. Enriched
  `ucie2_fdi_link_fsm` with a real multi-cycle RETRAIN (auto-returns to ACTIVE) and
  the full managed state set (L1/L2/LINKRESET/DISABLED + sticky LINKERROR with
  request-driven recovery); pinned the §C encoding (un-FLAGGED, impl-defined stable).
  New control-plane test `dv/pyuvm/test_link_fsm.py` (`make link-fsm`, in CI). The
  round-trip path is byte-identical by construction (it only ever requests ACTIVE, so
  the FSM never enters RETRAIN). Cold multi-phase training bring-up tracked as
  **Phase J item J3**.
- [x] **I2. `is_os` derivation + forwarding** — DONE. New FDI `lp_is_os` input drives
  the block is_os at ingress (framer → OS/data sync header); the deframer-recovered
  bit is forwarded on a new `pl_is_os` FDI RX output. Existing all-data stimulus ties
  `lp_is_os=0` so the round-trip is byte-identical; `make is-os` drives interleaved
  OS/data and checks the recovered flit-type per flit. Un-FLAGGED §B.1. (B2B seam
  is_os wiring tied 0 for now — tracked as **Phase J item J1** for when OS flits
  traverse B2B.)
- [x] **I3. `pl_flit_cancel` semantics** — DONE. Model: the adapter retracts a flit in
  flight (`pl_flit_cancel` with `pl_valid`) when the recovered block came through an RX
  datapath error — the RX FIFO overflow is tagged per-block on the RX CDC error channel
  (`wr_error`→`rd_error`) and surfaced at egress. New `dv/pyuvm/test_flit_cancel.py`
  (`make flit-cancel`, PW=160) forces a real burst-FIFO overflow with a dense stream and
  checks `rx_overflow` sets and post-overflow flits are retracted — which ALSO delivers
  the `rx_overflow` injection deferred from I5/I6. Byte-identical (no overflow → no
  cancel). Un-FLAGGED §B.
- [x] **I4. Management/sideband register mapping** to UCIe 2.0 — DONE. New
  `rtl/ucie2_mgmt_sideband.sv` serialises controller register accesses into
  UCIe-2.0-style sideband packets and completes them against a management register
  file (`REG_MGMT_BASE` window); the bridge routes the shared `mb_req_*` port by
  address (management space → sideband transport, else → the PIPE 7.1 msgbus, which
  is unchanged). `dv/pyuvm/test_mgmt.py` (`make mgmt`) verifies write/read-back, the
  unbacked-address status error, and a PHY-space regression. §F un-FLAGged — the
  LAST of the four FLAGGED contract items.
- [x] **I5. Active error-injection DV** — DONE (core). New `dv/pyuvm/test_err_inject.py`
  (`make err-inject`) drives the PIPE RX legal → corrupt (illegal sync headers) →
  legal and proves the deframer raises `sync_error`, drops `block_locked`, then
  **re-locks with the flits intact** (the loss-of-lock-AND-recovery path the round-trip
  only asserts never fires). Closes the item-12 RX-inject FLAG + the G21+ error path.
  Remainder folded into later work: active `rx_overflow`/backpressure-saturation
  injection needs a producer/consumer rate mismatch, natural to add with I6 (Gen6
  wide datapath / rate switch).
- [x] **I6. Gen6 PAM4 end-to-end** — DONE. The bridge routes the FDI TX block into
  the Gen6 raw wide datapath (previously the `g6_pl_*` TX input was tied off), gated
  by rate so the Gen5 default stays byte-identical. New `dv/pyuvm/test_gen6.py`
  (`make gen6`, built at the wide `PW=160` via `-GPW`) switches Rate to Gen6 through
  the mac_ctrl_fsm PhyStatus handshake and round-trips flits through the raw path —
  covering **both** Gen6 end-to-end and the live **Gen5→Gen6 rate switch**. (Active
  `rx_overflow`/backpressure injection still needs a pclk/lclk rate mismatch not
  present here — carried into I7.)
- [x] **I7. Constrained-random expansion + functional-coverage closure** — DONE. The
  `make fcov` driver gained seeded constrained-random stimulus (reproducible via
  `FCOV_SEED`): random payloads, OS/data flit-type interleave, and randomised FDI
  backpressure bubbles. New coverage points close the previously-FLAGGED error bins
  (`sync_error=1` via illegal PIPE-RX headers, `rx_overflow=1` via an RX-drain stall
  that overflows the burst FIFO) plus `is_os` flit-type and the full 8-state
  `fdi_state_e` link space. Functional coverage rises **39→53 bins, honest 100%**
  (error paths now included); this also lands the `rx_overflow`/backpressure injection
  deferred from I5/I6.
- [x] **I8. H3b** — full-duplex SV UVM tier + credit-based FDI seam + B2B
  trace-compare gate. *(done — closes Phase I)*
  - [x] **I8a.** Full-duplex SV UVM **UCIe** tier — new `dv/uvm/sv/b2b/b2b_ucie_fd_*`
    (a sided FDI-TX driver + RX monitor, a dual-direction scoreboard, `tb_b2b_ucie_fd`)
    on the existing `b2b_ucie_pcie_ucie_fd` harness, mirroring the green PyUVM
    `test_b2b_ucie_fd`. Both directions round-trip the shared vector; both bridges lock,
    no sync_error. Wired into `run-b2b` / `uvm-b2b` + CI (the `--binary` run happens in
    CI; lint-elaborates locally via `lint-b2b-uvm`).
  - [x] **I8b.** Full-duplex SV UVM **PCIe** tier — new `dv/uvm/sv/b2b/b2b_pcie_fd_*`
    (a sided PIPE-RX driver + far-TX/deframer-health monitor, a dual-direction
    scoreboard, `tb_b2b_pcie_fd`) on the existing `b2b_pcie_ucie_pcie_fd` harness,
    mirroring the green PyUVM `test_b2b_pcie_fd`. Both directions re-frame the shared
    pre-framed word vector; both bridges lock, no sync_error. Wired into `run-b2b` /
    `uvm-b2b` + CI (the `--binary` run happens in CI; lint-elaborates locally via
    `lint-b2b-uvm`).
  - [x] **I8c.** Byte-identical **B2B trace-compare gate** (PyUVM↔SV-UVM, both fd tiers) —
    shared column contract `dv/common/models/b2b_trace_format.py`; both full-duplex TBs
    emit one per-PCLK line of both bridges' observable outputs; `make trace-compare-b2b`
    diffs PyUVM vs SV-UVM per tier (CI-gating after `make b2b`/`uvm-b2b`). No RTL / no
    sacred single-bridge emitter touched. PyUVM traces + lint verified locally; the
    byte-identical diff runs in CI (SV `--binary`).
  - [x] **I8d.** Credit-based FDI seam (if long-burst flow control needs it) — **not needed
    (premise false, with evidence).** The FDI seam is rate-matched (both domains one
    synchronous 2 ns clock; egress drains 1 block/PCLK, inside the RX burst FIFO's no-
    overflow envelope) and RX-no-backpressure is a frozen crosscheck-B decision, so a
    credit seam would contradict the contract; the only overflow path is a fault, retracted
    by `pl_flit_cancel` (I3). `make b2b-longburst` drives a 32×-default burst through both
    fd tiers (full recovery both directions, no sync_error) as the standing guard — GATING
    in CI. Closes I8 / H3b / Phase I. See `docs/phase_i_design_completion.md` I8d.

### Phase J — future increments (uncommitted scope)

Phases A–I delivered a complete, green environment. Phase J is the **tracked
backlog** of explicitly-deferred future increments — the work previously scattered
as inline notes across this plan and the docs, now collected in one place so the
next session sees it at a glance. **Nothing here has committed scope**; each item
is picked up in its own separately-approved increment. Per-item detail (current
state, files, acceptance, risk) is in **`docs/phase_j_future_increments.md`**;
none of these may touch the frozen `rtl/ucie2_pipe7_pkg.sv` encodings or the sacred
`ucie2_roundtrip_test.sv` `run_phase` (J3 flags the one frozen-pkg risk).

**J.A — in-env actionable** (the local/CI toolchain is sufficient):
- [ ] **J1. B2B seam `is_os` threading** — thread the recovered `pl_is_os` across
  the two-bridge seam (bridge A → bridge B `lp_is_os`, currently tied `1'b0`),
  expose a `mid_pl_is_os` observation point, carry the flit-type in the B2B
  monitors + Python models, and drive interleaved OS/data B2B stimulus. The natural
  next item: small-medium, no frozen-pkg / no sacred-trace impact. (was I2 follow-up.)
- [ ] **J2. Directed msgbus transaction test** (new) — a directed `make msgbus`
  test covering `pipe7_msgbus_master`'s write-uncommitted, write-committed+ack, and
  watchdog-timeout/`rsp_error` paths (only incidentally exercised today by
  `test_mgmt`/`test_fcov`). Small, control-plane only.
- [ ] **J3. Cold multi-phase link-training bring-up** — a real cold
  RESET→(training phases)→ACTIVE sequence in `ucie2_fdi_link_fsm` (today a fast
  ACTIVE handshake that assumes a trained PHY), extending `test_link_fsm.py`.
  Prefer a counter-based approach reusing existing states; **adding new
  `fdi_state_e` encodings would touch the frozen pkg** — avoid if possible.
  (was I1 follow-up.)
- [ ] **J4. Line-coverage floor gate** — agree a baseline and enforce `>= NN%` in
  the advisory `[COV]` tier (stays post-gate, never folded into the green gate).
  (was Phase F increment 2 follow-up.)

- [x] **J10. Gen5 end-of-burst flush** (2026-12-29, owner decision; was random-tier backlog B1) - a burst whose
  bit count is not a multiple of `PIPE_WIDTH` (e.g. 7 blocks at 80b) used to leave its tail in the framer, lost to
  that burst and prepended to the next. Now `pipe7_tx_framer_gb` emits the tail as a zero-padded word (`flush` /
  `residue`), `pipe7_mac_datapath_ra` ends such a burst via `DP_FLUSH`/`DP_TAIL` before Electrical Idle, and
  `pipe7_rx_deframer_gb` drops the sub-block padding on RxElecIdle (`discard`; the bridge's `rx_elec_idle` input,
  previously unused). Bursts that end on a word boundary are cycle-identical (every PyUVM trace byte-identical
  before/after). Shipped: `make flush-tail` (W 80 + 160, two partial bursts + RxElecIdle-low negative control), the
  framing model's flush, random lengths 1..40 + corpus `b1-tail-1..4`. The formal gearbox wrapper ties `flush` off
  (its occupancy balance assumes full words) and leaves `discard` free.

**J.B — toolchain-gated** (needs an env this host / light CI lacks):
- [ ] **J5. `make waves-uvm` / `wave-uvm`** — an `` `ifdef WAVES `` `$dumpfile`
  hook in the SV UVM TB keyed off the reserved `-DWAVES` define + targets; needs
  the from-source UVM Verilator (Railway/Docker heavy image). (was Phase G
  increment 3 "Deferred".)
- [~] **J6. VCS/Xcelium mirror actual run** — execute the authored `dv/uvm/vcs`
  mirror on a licensed simulator; stays `[~]` until a commercial sim is available.
  (was item 16.)

**J.C — SV-tier parity follow-ups** (non-blocking, from the Phase D swarm notes):
- [ ] **J7. SV `mgmt_agent` (ctrl/msgbus)** — an SV-UVM-side control/msgbus agent so
  the ctrl-sweep tests (PyUVM-only today) have SV parity.
- [ ] **J8. SV framing model** — an SV framing model for true 3-way scoreboard
  parity (PyUVM already does 3-way; `trace_compare` covers the SV framing
  cross-check for now).

**J.D — uncommitted stretch:**
- [ ] **J9. Deeper/unbounded formal — k-induction on the gearbox** — strengthen the
  deframer-accumulator invariant (T3) to close an unbounded `prove`/k-induction
  beyond today's shallow bounded BMC (`pipe7_gearbox.sby` `mode bmc depth 12`).
  Off-gate, additive proof-engineering. (was item 21+.)

## 8. Per-commit green gate

Every commit keeps these green (the ones that run in this environment):

- `make lint` — RTL strict `-Wall` under apt Verilator.
- `make pyuvm` — PyUVM tier under apt Verilator.
- `make lint-uvm` — **lint only** of the SV UVM env (elaborate, no `--binary`).

CI/Railway additionally run the full `--binary` UVM build+run and the
`trace_compare` cycle-accurate gate.

## 9. References

- Env template: `~/proj/IP-axi-to-2apbs` (devcontainer, Dockerfiles,
  `.railway/railway.ts`, `docker/entrypoint.sh`, CI, `scripts/gen_report.py`).
- RTL/TB starting point: `~/proj/ucie_rdi_to_pcie6_pipe7` (`src/`, `test/cocotb`,
  `test/uvm`, `PLAN.md`, `docs/pipe71_spec_crosscheck.md`).
