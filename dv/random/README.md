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
| `gap_pct`,`gap_max` | 0 or 5..60 %, 1..4 | B2: % of flits preceded by a 1..`gap_max` lclk bubble; per gap the driver drops `lp_valid`, `lp_irdy` or both (data held) |
| `rxb_pct`,`rxb_max` | 0 or 5..60 %, 1..4 | B3: PHY model queues each TxData word and presents it after random idle `rx_valid` cycles (never dropped/reordered) |
| `ack_dly` | 0 or 1..6 | B3: extra lclk latency before `lp_stallack` answers `pl_stallreq` |

B2/B3 are drawn from a separate seed-derived RNG (`len` mapping unchanged), each group off for ~1/3 of seeds; the
schedules are generated in `dv/pyuvm/rr_stim.py` from `RR_SEED`/`RR_*` env (all unset => every hook is a no-op, so the
gate, `make pyuvm` and the SV trace are untouched). When B2 or B3 is on, the loopback also carries RxElecIdle
(as `test_flush_tail`). `corpus.json` configs without the new keys mean "knob off". `RUN_PCLK` grows with the knobs.

Per-job env: `RANDOM_SEED=S`, `RUN_PCLK=160+40*len` (+ knob slack), own `TRACE_DIR`/results file so jobs run in parallel safely.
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
- ~~B2 random inter-flit gaps / `lp_irdy` and `lp_valid` bubbles~~ - done 2027-01-01 (PyUVM-only; knobs `gap_pct`,
  `gap_max`). **B2b open:** gaps of >= 5 lclk cycles end the Gen5 burst inside the DUT (datapath drain window, then the
  B1 flush), so the DUT stream legitimately differs from the single-burst `frame_stream` model and checks 2 and 3
  (framer/model, python deframe) fail although check 1 (recovered == driven) holds once the PHY model carries
  RxElecIdle. Needs a burst-segmented golden model (split points from the observed TxElecIdle) in `env.py` and the SV
  scoreboard together, so it is not done; the sweep caps `gap_max` at 4. Repro:
  `python3 dv/random/rr.py job --seed 7000 --len 24 --gap-pct 100 --gap-max 5`.
- ~~B3 random PHY back-pressure / FDI stall-handshake timing~~ - partly done 2027-01-01: `rxb_pct`/`rxb_max`,
  `ack_dly`. **B3b open, not drivable without a contract change or a new scenario:** PIPE RX has no ready signal (so
  no back-pressure to model), `phy_status` only means completion of a `req_valid` control request (the roundtrip
  issues none; a spurious PhyStatus is illegal stimulus), and `pl_stallreq` only fires on a link-state change (none in
  the roundtrip, so `ack_dly` has probably no effect there; not separately proven). Re-use these knobs in B4/B5 scenarios (rate / power-down /
  link-state requests).
- B4 mixed OS/data flits (`lp_is_os`), Gen6 `PW=160` builds, rate switches (reuse `test_gen6`/`test_is_os` scoreboards).
- B5 random RX error injection (`test_err_inject` checks) and mgmt/msgbus register traffic.
- B6 B2B configs (`make b2b-*`) as a second rr config.

## Corpus
`corpus.json`: `[{"id","seed","config":"len=N","status":"open|fixed","fixed":bool,"note"}]`.
