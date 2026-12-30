# CLAUDE.md — ucie2-pipe7-bridge

Orientation for a Claude Code session in this repo.

## What this is

A ground-up **UCIe 2.0 ↔ PCIe PIPE 7.1** MAC-facing bridge IP in SystemVerilog,
verified by **two independently-authored, cycle-accurate testbenches** (PyUVM and
SystemVerilog UVM-on-Verilator). Full scope, decisions, and the phased build-out
are in **`PLAN.md` — read it first.**

**Current state (2026-09-19):** Phases A–H done, and **Phase I — design completion is
COMPLETE** (I1–I9 all landed): the four FLAGGED contract items resolved, error/recovery
paths, Gen6 end-to-end + rate switch, coverage closure, and H3b (full-duplex SV UVM UCIe
+ PCIe tiers, the byte-identical B2B trace-compare gate, and the long-burst FDI-seam
proof — the credit seam was evaluated and is not needed). A complete, green environment
with a Gen5+Gen6 datapath verified by both TBs + B2B integration. **Resuming an AI
session? Read `docs/AI_RESTART.md`** — the live work queue + handoff — then `PLAN.md` §7
Phase I and `docs/phase_i_design_completion.md`. New to the whole env: `docs/TUTORIAL.md`
(environment/commands) and `docs/DESIGN_AND_TB_TUTORIAL.md` (RTL + TB internals).

- **RTL/TB starting point:** `~/proj/ucie_rdi_to_pcie6_pipe7` (UCIe 1.0 RDI → PCIe
  6.x / PIPE 7.1). Mine its `src/`, `test/cocotb`, `test/uvm` for reusable blocks;
  move the source side to UCIe 2.0.
- **Env template:** `~/proj/IP-axi-to-2apbs` (devcontainer, Dockerfiles, Railway
  IaC, entrypoint, CI, report generator).

## Binding environment constraints (from `STARTING_PLAN`)

- **RTL** in `rtl/`; **two TBs** in `dv/` (`dv/pyuvm/`, `dv/uvm/`) that **track
  cycle-accurately** — enforced by a shared golden model + shared vectors + a
  per-cycle trace that `tools/trace_compare.py` diffs (PLAN §5).
- **Toolchain.** Local lint uses apt `verilator` + `iverilog`. The
  UVM `--binary` flow uses a **from-source UVM-capable Verilator ≥ 5.050** (the
  apt Verilator cannot elaborate UVM), same approach as the `IP-axi-to-2apbs`
  template.
- **This host only lint-checks the UVM code** — no full UVM compile/run here (the
  `--binary` build OOMs an ~8 GB / WSL ~5.7 GB box). Full UVM compile+run happens
  in **CI and the Railway container**. The **PyUVM tier does run locally**.
- **Railway** = a run-to-completion batch job (no listening port): `Dockerfile` +
  restart policy `NEVER` (service `ucie2-pipe7-bridge` in dv-swarm-kit's `.railway/railway.ts`).
- **GitHub** origin with a **Codespaces devcontainer + prebuild** carrying all
  tools.

## Green gate (run every commit, in this environment)

- `make lint` — RTL strict `-Wall` (apt Verilator).
- `make pyuvm` — PyUVM tier (apt Verilator).
- `make lint-uvm` — **lint/elaborate only** of the SV UVM env; never `--binary`
  here.

CI/Railway additionally run the full `--binary` UVM build+run and the
`trace_compare` cycle-accurate gate. Before claiming the UVM tier passes, say
where it ran (CI/Railway) — it is not run locally.

The SV UVM env (`dv/uvm/sv/`) is laid out **UVM-Cookbook style — one class per
file** under `{fdi_agent,pipe_agent,env,test}/`, pulled into the single package
`ucie2_pipe7_uvm_pkg` via an ordered `` `include `` list. `test/
ucie2_roundtrip_test.sv` is the **sacred per-cycle trace emitter** — its
`run_phase` fork order/sampling is what keeps `trace_compare` byte-identical;
never edit it structurally. `make eda-playground` regenerates a paste-ready EDA
Playground bundle in `dv/uvm/eda_playground/` (off-gate; `make eda-check` guards
drift). A local UVM-capable Verilator + `UVM_HOME` exist at
`~/verilator{,/test_regress/t/uvm}`, so `make lint-uvm` **does** elaborate
locally (unset `VERILATOR_ROOT` if your shell exports one).

Two **post-gate, additive** tiers sit outside that gate and must never be folded
into it: `make coverage` (advisory RTL line coverage, `[COV] line=NN.N%`) and
`make formal` (SymbiYosys **bounded** model check, `[FORMAL] <job>: BMC depth N
PASSED`). `make formal` uses apt `yosys` + SymbiYosys (YosysHQ/sby) + `z3`, and skips with exit 0 where those are absent. Its
properties live in `formal/*_formal.sv` boundary wrappers; `rtl/` is never edited
(see `README.md` → "Formal").

Two **opt-in, off-gate** observability/ops switches, both no-ops by default:
`PKT_TRACK=1` (`make pyuvm`/`make uvm`) adds `[PKT]` packet-tracking log lines
tracing each flit DRIVE→TXWORD→RECOVER in both TBs — zero sim-time logging in the
drivers/monitors (never the sacred `ucie2_roundtrip_test.sv` run_phase), so the
byte-identical trace is unchanged (verified). `make shell` / `make uvm-shell` open a
terminal into a running container (Codespaces/Railway/Docker) via `docker/shell.sh`
+ the entrypoint's `shell`/`KEEP_ALIVE=1`/`DEBUG_SHELL=1` hooks — on Railway the
batch job must be deployed with `KEEP_ALIVE=1` for `railway ssh` to have something
to attach to.

## Locked scope (decided 2026-08-31 — see PLAN §2)

- **UCIe side: FDI** (Flit-Aware D2D Interface), UCIe 2.0. Not RDI — the
  predecessor's RDI blocks are a structural reference, re-derived as FDI flit
  TX/RX with FDI flow control + state-machine handshake.
- **Gen5 + Gen6** both in scope (Gen6 = 64 GT/s PAM4 FLIT).
- **Microarchitecture is the maintainer's call** per block ("most logical path");
  the plan fixes only the FDI/PIPE boundary contract.

**Item 0 (spec cross-check) is DONE — `rtl/ucie2_pipe7_pkg.sv` encodings are FROZEN.**
Every literal is cited or `// FLAGGED` in `docs/ucie2_pipe71_spec_crosscheck.md`
(FDI signal list, PIPE 7.1 encodings reused from the predecessor, Gen5 framing,
msgbus/register map). FDI transfer = 128b, maps 1:1 to the internal `{is_os,data128}`
block. The four FLAGGED contract items (fdi_state encoding, is_os derivation,
pl_flit_cancel, UCIe-2.0 management mapping) are all **RESOLVED** in Phase I
(I1/I2/I3/I4); `ucie2_pipe7_pkg.sv` encodings stay frozen.

## Local toolchain reality

The reproducible envs (`.devcontainer/`, `Dockerfile*`, CI) install apt
`verilator`/`iverilog` + a from-source UVM Verilator. The Makefile takes
`VERILATOR`/`IVERILOG` overrides so local runs work with whatever is on PATH;
`LOCAL=1` opts in to a from-source `~/verilator` + `/usr/bin/python3` env. `cocotb` + `pyuvm` 4.0.1 are present
locally (PyUVM tier runs here). The functional-coverage tier (`make fcov`,
Phase C item 12) uses `cocotb_coverage` on the **independent Icarus** engine in
CI; it can also be run locally under Verilator (`make fcov FCOV_SIM=verilator`,
needs `pip install "cocotb==1.9.2" "cocotb_coverage==1.2.0" "pyuvm==4.0.1"`).
Local system Icarus is 11.0 (too old — SV package syntax); CI uses apt Icarus 12.

`make tools` audits the whole toolchain (core/formal/waves/heavy tiers) and
installs the missing light-tier pieces via apt+pip; `make tools-check` reports
only (non-zero exit iff a *core* tool is absent — safe as a CI/audit gate). The
from-source UVM Verilator is opt-in (`make tools TOOLS_HEAVY=1`) since it OOM-heavy
builds for minutes; logic in `tools/check_tools.sh`, tracking the `Dockerfile*`
recipes.

## Repo / workflow gotchas

- **`origin` is SSH (`git@github.com:markrthomas/ucie2-pipe7-bridge.git`) and SSH
  auth typically fails in this env.** Push over HTTPS instead (matches the sibling
  repos): `git push https://github.com/markrthomas/ucie2-pipe7-bridge.git main`.
- **Auto mode (SOP, decided 2026-10-16): proceed branch → PR → merge without
  asking.** For work the user has asked you to do, don't stop to ask before
  committing/pushing: branch off `main`, push over HTTPS, open a ready-for-review
  PR, then (per the workspace "Finish what you open" SOP) review the diff, wait
  for green CI, merge, and delete the branch. Never commit directly on `main`.
  Still stop and leave the PR open for the user where the workspace SOP says to
  (high probability of a mistake: RTL/DUT behaviour changes, changes to what a
  regression checks, anything unverifiable end-to-end here, red/unrun CI, or a
  reviewer asking for changes).
- Durable knowledge goes in tracked docs (`PLAN.md`, `docs/`, this file), not a
  scratch NOTES file.
- End commit messages with:
  `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`

## Random regression

`make rr-build`, `make rr N=.. JOBS=.. [SEED=..]`, `make rr-triage RUN=dv/random/runs/<ts>`, `make rr-replay`
(`dv/random/`, see its README; CI replays the corpus in `uvm-verilator.yml`, `make stress` = `rr-replay`). Seeded random flit length/payload through the PyUVM roundtrip env and its existing
3-way scoreboard; local, no UVM `--binary`. Results: `dv/random/runs/<ts>/results.jsonl`. Off-gate (not in `check`/`ci`).
Proven to have teeth: a 1-bit corruption in `rtl/ucie2_fdi_egress.sv` fails 20/20 jobs. Lengths 1..40, including
partial 8-block groups since the end-of-burst flush (2026-12-29: framer zero-pads the tail, RX drops it on
RxElecIdle; `make flush-tail` unit-tests it, corpus `b1-tail-*` gates it).

## Agent swarms (repo notes)
The swarm itself is the shared kit described in the block below; this repo's profile is `.claude/swarm.env`
(envs: `pyuvm uvm b2b fcov trace-compare`; gate: `make check`; cross-check: `make trace-compare`; container batch
`make metrics` over `METRICS_FLOWS` (incl. `uvm`, run with the image's UVM Verilator via `MAKE_OVERRIDES`; `uvm` is
NOT_RUN outside the image; `trace-compare` is in that list, so it is not re-run after), 6 GB floor via `MIN_MEM_MB`; `METRICS=yes` since 2026-12-04). Repo rules the agents
must keep: `dv/uvm/sv/test/ucie2_roundtrip_test.sv` is the sacred per-cycle trace emitter - never edit its
`run_phase` structurally; `rtl/ucie2_pipe7_pkg.sv` encodings are frozen; the `--binary` UVM build runs only in
CI / the container - say where it ran. Railway builds `docker/Dockerfile.railway` (settings: dv-swarm-kit's `.railway/railway.ts`, the one IaC file for the `GitHub-Container-Runs` project - never a per-repo `.railway/railway.ts`); the kit entrypoint
keeps `KEEP_ALIVE` / `DEBUG_SHELL` / `shell` for `docker/shell.sh` and `docker/remote.sh`. Random regression present
(`dv/random/`, bootstrapped by Swarm B 2026-12-29); `RR_STATUS` in `.claude/swarm.env` is flipped to `present` by hand.

<!-- swarm-kit:begin (managed by markrthomas/dv-swarm-kit sync.sh — edit the kit, not this block) -->
## Agent swarms, run targets and tokens (swarm-kit)

This repo carries the shared **DV swarm kit** (`markrthomas/dv-swarm-kit`, version in `.claude/swarm-kit.version`).
Its repo-specific settings are **`.claude/swarm.env`** (`make swarm-profile` prints them); everything else in the
kit is identical across repos — change it in the kit and re-sync, never fork it here.

- **Swarm A** — end-to-end re-verification: `make swarm` (`docker/swarm-task.md`; swarm-manager + one
  dv-env-tester per `DV_ENVS` entry + infra-agent + dv-runner).
- **Swarm B** — random regression: `make swarm-rr` (`docker/rr-swarm-task.md`; rr-manager + rr-runner / rr-triage /
  rr-debugger / rr-test-author). With `RR_STATUS=bootstrap` it first builds `make rr-build/rr/rr-triage/rr-replay`
  (the `rr-bootstrap` skill), then flips the flag to `present`.
- **Plan-driven swarm** — write `docs/SWARM_PLAN.md` with front-matter `status: ready` and push it to `main`
  (`.github/workflows/plan-swarm.yml` runs `docker/plan-swarm-task.md`; reset to `status: draft` after it lands).
- Model provider: `SWARM_MODEL_PROVIDER=anthropic` (default) or `kimi` (`docker/provider-env.sh`; kimi sends repo
  contents to Moonshot - never for proprietary IP). One-off headless task: `docker/entrypoint.sh agent "<task>"`.
- Status board: `make board`; workers report via `python3 tools/swarm/board.py` (the `board-report` skill).
- Heavy targets (`HEAVY_TARGETS`) run one at a time: `make heavy T=<target>`. Headless Bash is limited to
  `.claude/settings.json`. `make swarm-dry` shows what a swarm run would execute; `make swarm-kit-check` checks drift.

Doctrine (all agents): verify every claim against a real artifact ("no artifact = not verified"); never weaken or skip
a checker to get green; a skip is "not run", not a pass; keep the RTL assertion-free; DUT behaviour changes are the
owner's call (write them up, don't merge them); branches `swarm/<date>-<topic>`; never push to `main`, never force-push.
Return findings as verdict + evidence (file:line / command + 3-10 line excerpt) + next step — no log dumps.

**Where it runs** (same image everywhere: the Dockerfile `tools` stage, plus the repo for `full`):
| where | how | credentials |
|---|---|---|
| GitHub Actions | Actions → **swarm** → Run workflow (task: Swarm A or B) | repo secret `CLAUDE_CODE_OAUTH_TOKEN` |
| Codespaces | open a Codespace (`.devcontainer/`), then `make swarm`, `make swarm-rr` or `make batch` | Codespaces secret `CLAUDE_CODE_OAUTH_TOKEN`; `GITHUB_TOKEN` is injected |
| Railway | batch service built from `railway.toml` (`docker/Dockerfile.railway` = CI's public `dv-tools:tools-main` toolchain + the repo; on demand: Redeploy, or a non-docs push); swarm service: start command `docker/entrypoint.sh swarm [--task docker/rr-swarm-task.md]` | service variables `CLAUDE_CODE_OAUTH_TOKEN` (swarm only) and `GITHUB_TOKEN` (fine-grained PAT: this repo, Contents read+write) |

**DV metrics + dashboard** (`metrics/`, kit-owned code; this repo's `metrics/metrics.json` says what it measures):
`make metrics` (runs + measures `METRICS_FLOWS`, parses real artifacts, runs an out-of-gate yosys generic synth +
verilator lint into `metrics/metrics.db`: verification / design / compute / AI domains incl. tokens and cost per
changed line, advisory regression flags),
`make dashboard` (`metrics/dashboard.html`), `make rr-metrics RUN=..`, `make railway-import`. Every value is measured / estimated /
not_attributable; a missing artifact is NOT_RUN, never filled in. Metrics are **not on the gate**: never add them to
`regress`/`check`/`ci`, never make a DV env do extra work for a number. `METRICS_IMPL=repo` = the repo keeps its own
collector. Details: `metrics/README.md`.

Batch results go to the `metrics-data` branch (`runs/<UTC>-<sha>/`), never to `main`: automatically on Railway
(when `GITHUB_TOKEN` is set), elsewhere only with `PUBLISH_METRICS=1`. Tokens live only in
GitHub/Codespaces/Railway secret stores — never in the repo, the image, a log or a chat.
<!-- swarm-kit:end -->
