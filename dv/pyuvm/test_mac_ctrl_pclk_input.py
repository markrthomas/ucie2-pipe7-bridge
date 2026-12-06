"""Directed unit test of pipe7_mac_ctrl_fsm in its PCLK-as-PHY-input mode (PCLK_IS_PHY_INPUT=1).

The bridge instantiates the MAC control FSM with PCLK_IS_PHY_INPUT=0 (PCLK is a PHY output), so
its PCLK-input rate/width handshake - PclkChangeOk -> PclkChangeAck -> PhyStatus, PIPE 7.1
sec. 8.4.1 - is never exercised through the bridge. This test elaborates the module ON ITS OWN
(TOPLEVEL=pipe7_mac_ctrl_fsm, -GPCLK_IS_PHY_INPUT=1, -GTIMEOUT_CYCLES=16) and checks that
handshake end to end:

  * Rate (Gen5 -> Gen6) and Width (W_160 -> W_80) changes in P0: TxElecIdle asserted, the
    new value applied, PclkChangeAck held LOW until the PHY raises PclkChangeOk, then HIGH
    until PhyStatus completes the request (done pulse, ack dropped, busy cleared);
  * the completion watchdog in the PclkChangeOk wait: a PHY that never raises PclkChangeOk
    makes the FSM abort with a req_error pulse after TIMEOUT_CYCLES, recover to idle and
    never assert PclkChangeAck;
  * legality: after PowerDown -> P2 a Rate request is rejected (req_error, rate unchanged).

Control plane only: no flits, no trace file. Runs in the PyUVM tier (`make mac-ctrl-pclk`).
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly

# ucie2_pipe7_pkg encodings
REQ_POWER, REQ_RATE, REQ_WIDTH = 0, 1, 2
PD_P0, PD_P1, PD_P2 = 0x0, 0x2, 0x3
RATE_GEN5, RATE_GEN6 = 4, 5
W_80, W_160 = 3, 4
TIMEOUT_CYCLES = 16     # must match -GTIMEOUT_CYCLES in the make target


def _i(handle):
    return int(handle.value)


async def _edge(dut):
    """Advance one pclk and settle, so outputs are read after the edge's NBA updates."""
    await RisingEdge(dut.pclk)
    await ReadOnly()


async def _request(dut, kind, power_down=PD_P0, rate=RATE_GEN5, width=W_160, rxwidth=W_160):
    """Present one request for a single cycle (the FSM must be idle)."""
    await RisingEdge(dut.pclk)
    assert _i(dut.busy) == 0, "request issued while busy"
    dut.req_valid.value = 1
    dut.req_kind.value = kind
    dut.req_power_down.value = power_down
    dut.req_rate.value = rate
    dut.req_width.value = width
    dut.req_rxwidth.value = rxwidth
    await RisingEdge(dut.pclk)
    dut.req_valid.value = 0


async def _rw_change(dut, kind, ok_delay, **req):
    """Run one Rate/Width change through the PCLK-input handshake; check every step."""
    await _request(dut, kind, **req)
    await ReadOnly()
    assert _i(dut.busy) == 1 and _i(dut.tx_elec_idle) == 0xF, "change not started with TxElecIdle"
    # PclkChangeAck must stay low until the PHY says it is ready.
    for _ in range(ok_delay):
        await _edge(dut)
        assert _i(dut.pclk_change_ack) == 0, "PclkChangeAck before PclkChangeOk"
        assert _i(dut.done) == 0 and _i(dut.req_error) == 0
    await RisingEdge(dut.pclk)
    dut.pclk_change_ok.value = 1
    await _edge(dut)
    await _edge(dut)
    assert _i(dut.pclk_change_ack) == 1, "PclkChangeAck not raised after PclkChangeOk"
    await RisingEdge(dut.pclk)
    dut.pclk_change_ok.value = 0
    # ack holds until PhyStatus completes the request
    for _ in range(3):
        await _edge(dut)
        assert _i(dut.pclk_change_ack) == 1 and _i(dut.busy) == 1 and _i(dut.done) == 0
    await RisingEdge(dut.pclk)
    dut.phy_status.value = 1
    await RisingEdge(dut.pclk)
    dut.phy_status.value = 0
    await ReadOnly()
    assert _i(dut.done) == 1, "no done pulse after PhyStatus"
    assert _i(dut.pclk_change_ack) == 0, "PclkChangeAck not dropped at completion"
    assert _i(dut.busy) == 0 and _i(dut.req_error) == 0
    await _edge(dut)
    assert _i(dut.done) == 0, "done is not a single-cycle pulse"


@cocotb.test()
async def mac_ctrl_pclk_input(dut):
    cocotb.start_soon(Clock(dut.pclk, 2, units="ns").start())
    for name in ("req_valid", "req_kind", "req_power_down", "req_rate", "req_width",
                 "req_rxwidth", "phy_status", "pclk_change_ok"):
        getattr(dut, name).value = 0
    dut.reset_n.value = 0
    for _ in range(4):
        await RisingEdge(dut.pclk)
    dut.reset_n.value = 1
    await _edge(dut)
    assert _i(dut.power_down) == PD_P0 and _i(dut.busy) == 0 and _i(dut.pclk_change_ack) == 0

    # 1. Rate Gen5 -> Gen6 through PclkChangeOk / PclkChangeAck / PhyStatus.
    await _rw_change(dut, REQ_RATE, ok_delay=5, rate=RATE_GEN6)
    assert _i(dut.rate) == RATE_GEN6, f"rate {_i(dut.rate)} != Gen6"
    dut._log.info("PCLK-input Rate change Gen5 -> Gen6: OK")

    # 2. Width W_160 -> W_80 (TX + RX), PclkChangeOk already pending on the first wait cycle.
    await _rw_change(dut, REQ_WIDTH, ok_delay=0, width=W_80, rxwidth=W_80)
    assert _i(dut.width) == W_80 and _i(dut.rx_width) == W_80, "width not applied"
    assert _i(dut.rate) == RATE_GEN6, "width change disturbed rate"
    dut._log.info("PCLK-input Width change W_160 -> W_80: OK")

    # 3. Watchdog: PclkChangeOk never comes -> req_error after TIMEOUT_CYCLES, back to idle,
    #    PclkChangeAck never asserted.
    await _request(dut, REQ_RATE, rate=RATE_GEN5)
    waited = 0
    while True:
        await _edge(dut)
        waited += 1
        assert _i(dut.pclk_change_ack) == 0, "PclkChangeAck without PclkChangeOk"
        if _i(dut.req_error):
            break
        assert waited <= TIMEOUT_CYCLES + 4, "watchdog never fired in the PclkChangeOk wait"
    assert waited >= TIMEOUT_CYCLES - 1, f"watchdog fired early ({waited} cycles)"
    await _edge(dut)
    assert _i(dut.busy) == 0 and _i(dut.req_error) == 0, "FSM did not recover to idle"
    dut._log.info(f"PCLK-input watchdog: aborted after {waited} cycles, recovered: OK")

    # 4. Legality: PowerDown -> P2, then a Rate request is rejected with no change.
    await _request(dut, REQ_POWER, power_down=PD_P2)
    await RisingEdge(dut.pclk)
    dut.phy_status.value = 1
    await RisingEdge(dut.pclk)
    dut.phy_status.value = 0
    await ReadOnly()
    assert _i(dut.done) == 1 and _i(dut.power_down) == PD_P2
    rate_before = _i(dut.rate)
    await _request(dut, REQ_RATE, rate=RATE_GEN6 if rate_before != RATE_GEN6 else RATE_GEN5)
    await ReadOnly()
    assert _i(dut.req_error) == 1 and _i(dut.busy) == 0, "Rate change in P2 not rejected"
    assert _i(dut.rate) == rate_before, "rejected request changed the rate"
    dut._log.info("PCLK-input: Rate request in P2 rejected: OK")
