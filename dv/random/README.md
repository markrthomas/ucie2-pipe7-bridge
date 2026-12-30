# Random regression (dv/random)

Seeded random regression over the **PyUVM roundtrip env** (Verilator, `dv/pyuvm/test_roundtrip.py`) and its existing
3-way scoreboard (recovered == driven, DUT TxData == framing model, deframe(DUT stream) == driven). No new checker.
Driver: `rr.py`. Runs locally; no UVM `--binary` build.

## Contract
- `make rr-build` - verilate once into `dv/random/build/sim` (via `dv/pyuvm` Makefile, separate `SIM_BUILD`).
- `make rr N=<jobs> JOBS=<parallel> [SEED=<base>]` - seeds `SEED+i` (default base 1). Writes
  `dv/random/runs/<UTC ts>/results.jsonl`, one line per job
  `{"job","seed","config","status","signature","log","repro"}`; prints `rr run: <dir> seed_base=<s> jobs=<N> fail=<F>`;
  exit non-zero iff F > 0. `runs/` is git-ignored.
- `make rr-triage RUN=<dir>` - clusters FAILs by normalised signature, one line per cluster (count + repro); writes
  `<dir>/triage.json` (consumed by `make rr-metrics`).
- `make rr-replay` - reruns every `corpus.json` entry; entries with `"fixed": true` must PASS (the gate; ~1 s/entry).
  CI runs `make rr-build && make rr-replay` in `uvm-verilator.yml` (since 2026-12-29); `make stress` is an alias.
- One job alone: `python3 dv/random/rr.py job --seed S --len L` (the `repro` field).

## Knobs (derived from the seed, so a seed alone reproduces a job)
| knob | range | meaning |
|---|---|---|
| `len` | 1..40 | number of random 128b data flits (`gen_vectors.py --profile random --seed S`) |

Per-job env: `RANDOM_SEED=S`, `RUN_PCLK=160+40*len`, own `TRACE_DIR`/results file so jobs run in parallel safely.
Determinism: same seed => byte-identical `bridge.trace` (checked by md5 of two runs).

## Known constraint (finding)
~~`len % 8 != 0` excluded~~ - **resolved 2026-12-29 (B1).** Before, the framer only emitted whole 80-bit words, so a
burst that did not end on a word boundary (any length that is not a multiple of 8 blocks) left its tail in the framer:
7 flits drive -> 6 recovered. The owner chose an end-of-burst flush: the framer sends the tail as one zero-padded word,
the datapath ends the burst at Electrical Idle, and the RX deframer drops the padding on RxElecIdle. The sweep now
draws `len` 1..40; corpus anchors `b1-tail-1..4` (len 1, 7, 13, 39) gate it, and `make flush-tail` covers two
back-to-back partial bursts plus the RxElecIdle discard.

## Stimulus backlog
- ~~B1 partial-group tails (`len % 8 != 0`)~~ - done 2026-12-29 (end-of-burst flush, see above).
- B2 random inter-flit gaps / `lp_irdy` and `lp_valid` bubbles (needs the driver sequence to take a gap schedule; the
  SV UVM roundtrip trace must stay byte-identical, so keep it PyUVM-only).
- B3 random PHY back-pressure (`phy_status`/rx stalls) and FDI stall-handshake timing.
- B4 mixed OS/data flits (`lp_is_os`), Gen6 `PW=160` builds, rate switches (reuse `test_gen6`/`test_is_os` scoreboards).
- B5 random RX error injection (`test_err_inject` checks) and mgmt/msgbus register traffic.
- B6 B2B configs (`make b2b-*`) as a second rr config.

## Corpus
`corpus.json`: `[{"id","seed","config":"len=N","status":"open|fixed","fixed":bool,"note"}]`.
