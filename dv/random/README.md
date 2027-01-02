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
| `gap` | 0..4 (off ~1/3) | B2: max idle lclk cycles (`lp_valid=lp_irdy=0`) before each flit; per flit drawn 0..gap |
| `bub` | 0..3 (off ~1/3) | B2: max lclk cycles a flit is offered with `lp_valid=1`, `lp_irdy=0` (no transfer) before irdy rises |
| `rxs` | 10/25/50 % (off ~1/3) | B3: % of pclk cycles the PHY loopback withholds `rx_valid` (words queue, order kept) |
| `ack` | 1..6 (off ~1/3) | B3: max extra lclk before `lp_stallack` answers `pl_stallreq` (FDI stall handshake; in this env the stall occurs at link bring-up, so it stretches bring-up and exercises `pl_trdy` hold-off) |

Knobs come from a second RNG (`seed ^ 0xB2B3`), so `len` per seed is unchanged; sweep config is clamped to
`gap+bub <= 4` (see finding). Env vars `RR_GAP/RR_BUB/RR_RXSTALL_PCT/RR_ACK_DLY/RR_KNOB_SEED` are read by
`dv/pyuvm/agents/fdi_agent.py` and `test_roundtrip.py`; all default 0, so the default schedule (and the SV UVM trace
cross-check, `make trace-compare`) is untouched. Corpus configs may list knobs: `len=33 gap=4`.
`job` takes `--gap --bub --rxs --ack`.

Per-job env: `RANDOM_SEED=S`, `RUN_PCLK=160+40*len`, own `TRACE_DIR`/results file so jobs run in parallel safely.
Determinism: same seed => byte-identical `bridge.trace` (checked by md5 of two runs).

## Known constraint (finding)
~~`len % 8 != 0` excluded~~ - **resolved 2026-12-29 (B1).** Before, the framer only emitted whole 80-bit words, so a
burst that did not end on a word boundary (any length that is not a multiple of 8 blocks) left its tail in the framer:
7 flits drive -> 6 recovered. The owner chose an end-of-burst flush: the framer sends the tail as one zero-padded word,
the datapath ends the burst at Electrical Idle, and the RX deframer drops the padding on RxElecIdle. The sweep now
draws `len` 1..40; corpus anchors `b1-tail-1..4` (len 1, 7, 13, 39) gate it, and `make flush-tail` covers two
back-to-back partial bursts plus the RxElecIdle discard.

## B2 finding (model limit, open corpus entry `b2-burst-split-open`)
~5 or more consecutive lclk with no flit transfer (`gap`+`bub` per flit, e.g. seed 2017 `len=40 gap=3 bub=2`) ends the
burst in the datapath FSM (`DP_DATA`, `drain_cnt`): the B1 flush then zero-pads a partial word mid-stream. Scoreboard
result: DUT 66 words vs model 65, round-trip 33 recovered vs 40 driven. The loopback also does not mirror
`tx_elec_idle` to `rx_elec_idle`, so the padding is not dropped. Not a DUT bug as such: the framing model is a single
burst and the scoreboard was deliberately left unchanged. To cover long gaps: make the model burst-aware (segment at
idle, pad each tail) and loop TxElecIdle to RxElecIdle, in the golden model + scoreboard together. RTL not touched.

## B3 scope
Supported: rx_valid stalls (deframer accumulates across gaps) and stall-ack latency. Not supported: TX-side PHY
back-pressure - the PIPE TX path has no ready input (framer output is unconditional) and `phy_status` only
completes rate/power changes, which this roundtrip env never issues (that is B4/B5 territory).

## Stimulus backlog
- ~~B1 partial-group tails (`len % 8 != 0`)~~ - done 2026-12-29 (end-of-burst flush, see above).
- ~~B2 random inter-flit gaps / `lp_irdy` and `lp_valid` bubbles~~ - done 2027-01-02 (`gap`, `bub`; PyUVM-only,
  envelope gap+bub <= 4, longer = B2 finding above; follow-up: burst-aware model).
- ~~B3 random PHY back-pressure / FDI stall timing~~ - done 2027-01-02 for rx stalls + stall-ack delay (`rxs`, `ack`);
  TX back-pressure / `phy_status` not supportable by the current interfaces (see B3 scope).
- B4 mixed OS/data flits (`lp_is_os`), Gen6 `PW=160` builds, rate switches (reuse `test_gen6`/`test_is_os` scoreboards).
- B5 random RX error injection (`test_err_inject` checks) and mgmt/msgbus register traffic.
- B6 B2B configs (`make b2b-*`) as a second rr config.

## Corpus
`corpus.json`: `[{"id","seed","config":"len=N","status":"open|fixed","fixed":bool,"note"}]`.
