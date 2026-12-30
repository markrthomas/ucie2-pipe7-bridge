"""Directed unit test of the Gen5 end-of-burst flush (dv/random README B1, 2026-12-29).

Elaborates pipe7_mac_datapath_ra ON ITS OWN (TOPLEVEL=pipe7_mac_datapath_ra, -GPIPE_WIDTH=<W>) with a
PHY loopback that also carries Electrical Idle (rx_elec_idle follows tx_elec_idle one pclk late, as a
real link does), and drives TWO back-to-back bursts whose bit count is not a multiple of the word width
(7 blocks: 910 bits). Before the flush, the first burst's tail stayed in the framer and was prepended
to the second burst; now:

  * test_two_partial_bursts: the framer emits each tail as a zero-padded word, the datapath only
    starts the next burst after Electrical Idle, the RX deframer drops the padding on RxElecIdle,
    and every driven block comes back in order with no sync_error. Also checks TxDataValid is
    never high while TxElecIdle is asserted, and the per-burst word count ceil(bits / W).
  * test_no_discard_negative: the same stimulus with rx_elec_idle held low (the padding is NOT
    dropped) must corrupt the second burst -- proves the RX discard is what makes the first test
    pass, so it has teeth.

Unit test only: no trace file. Runs in the PyUVM tier (`make flush-tail`, W = 80 and 160).
"""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, ReadOnly, Timer

RATE_GEN5 = 4
PD_P0 = 0x0
BLOCK_BITS = 130
import os
DEBUG = bool(os.environ.get('FT_DEBUG'))
BURST = 7          # blocks per burst: 7 * 130 = 910 bits, a partial word at W = 80 and W = 160


def _i(h):
    return int(h.value)


async def _run(dut, discard_on: bool, seed: int):
    width = len(dut.tx_data)
    rng = random.Random(seed)
    bursts = [[rng.getrandbits(128) for _ in range(BURST)] for _ in range(2)]

    cocotb.start_soon(Clock(dut.clk, 2, units="ns").start())
    for n in ("g5_pl_cnt", "g5_pl_data0", "g5_pl_is_os0", "g5_pl_data1", "g5_pl_is_os1",
              "g6_pl_valid", "g6_pl_data", "rx_data", "rx_valid", "rx_elec_idle",
              "pam4_restricted_levels", "data_enable"):
        getattr(dut, n).value = 0
    dut.rate.value = RATE_GEN5
    dut.power_down.value = PD_P0
    dut.reset_n.value = 0
    await Timer(5, units="ns")
    dut.reset_n.value = 1

    recovered, words, errors = [], [], []
    state = {"ei_q": 1}

    async def phy_and_monitor():
        # Loopback with a one-pclk delay; RxElecIdle follows TxElecIdle (or is held low).
        # TX outputs are registered: read them after the rising edge, then drive this cycle's RX
        # inputs. The deframer's outputs are combinational on those inputs, so read them at the
        # falling edge (what the next rising edge latches), never right after the rising edge,
        # where they still see last cycle's inputs against the updated accumulator.
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            txv, txd, ei = _i(dut.tx_data_valid), _i(dut.tx_data), _i(dut.tx_elec_idle)
            if txv:
                words.append(txd)
                if ei != 0:
                    errors.append(f"tx_data_valid high while tx_elec_idle={ei:x}")
            await Timer(0.5, units="ns")          # leave ReadOnly before driving
            dut.rx_data.value = txd
            dut.rx_valid.value = txv
            dut.rx_elec_idle.value = int(ei != 0) if discard_on else 0
            await FallingEdge(dut.clk)
            await ReadOnly()
            cnt = _i(dut.g5_rx_cnt)
            if cnt >= 1:
                recovered.append(_i(dut.g5_rx_data0))
            if cnt >= 2:
                recovered.append(_i(dut.g5_rx_data1))
            if _i(dut.sync_error):
                errors.append("sync_error")
            if DEBUG:
                dut._log.info(f"cyc st={_i(dut.state)} de={_i(dut.data_enable)} txv={txv} ei={ei:x} rxv={_i(dut.rx_valid)} "
                              f"rxei={_i(dut.rx_elec_idle)} rxcnt={cnt} lock={_i(dut.block_locked)} se={_i(dut.sync_error)} "
                              f"fill={_i(dut.framer.fill)} rfill={_i(dut.deframer.rfill)}")

    cocotb.start_soon(phy_and_monitor())

    async def drive(blocks):
        q = list(blocks)
        while q:
            dut.data_enable.value = 1
            dut.g5_pl_cnt.value = 1
            dut.g5_pl_data0.value = q[0]
            await ReadOnly()
            took = _i(dut.g5_pl_acc)
            await RisingEdge(dut.clk)
            if took:
                q.pop(0)
        dut.data_enable.value = 0
        dut.g5_pl_cnt.value = 0

    for b in bursts:
        await drive(b)
        # Burst over: wait for the datapath to drain (flush + tail) and reach Electrical Idle.
        for _ in range(200):
            await RisingEdge(dut.clk)
            await ReadOnly()
            if _i(dut.tx_elec_idle) == 0xF and not _i(dut.in_data_phase):
                break
        else:
            errors.append("datapath never returned to Electrical Idle after a burst")
        await Timer(0.5, units="ns")
        for _ in range(4):
            await RisingEdge(dut.clk)

    exp = bursts[0] + bursts[1]
    per_burst_words = -(-BURST * BLOCK_BITS // width)       # ceil: the tail goes out zero-padded
    return width, exp, recovered, words, per_burst_words, errors


@cocotb.test()
async def test_two_partial_bursts(dut):
    width, exp, got, words, pbw, errors = await _run(dut, discard_on=True, seed=0xF1A5)
    dut._log.info(f"[FLUSH] W={width} driven={len(exp)} recovered={len(got)} tx_words={len(words)} "
                  f"(expect {2 * pbw}) errors={len(errors)}")
    assert not errors, errors[:5]
    assert len(words) == 2 * pbw, f"{len(words)} TxData words, expected {2 * pbw}"
    assert got == exp, (f"recovered {len(got)} blocks vs {len(exp)} driven; first diff at "
                        f"{next((i for i in range(min(len(got), len(exp))) if got[i] != exp[i]), min(len(got), len(exp)))}")


@cocotb.test()
async def test_no_discard_negative(dut):
    width, exp, got, words, pbw, errors = await _run(dut, discard_on=False, seed=0xF1A5)
    corrupted = (got != exp) or bool(errors)
    dut._log.info(f"[FLUSH-NEG] W={width} RxElecIdle held low: recovered={len(got)}/{len(exp)} "
                  f"errors={len(errors)} -> {'corrupted (expected)' if corrupted else 'NOT corrupted'}")
    assert got[:BURST] == exp[:BURST], "first burst must survive either way (nothing precedes it)"
    assert corrupted, "without the RxElecIdle discard the padding should misalign the second burst"
