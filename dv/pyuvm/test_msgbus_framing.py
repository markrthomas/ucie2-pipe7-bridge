"""Directed unit test of pipe7_msgbus_master's M2P framing (PIPE 7.1 message bus).

Elaborates pipe7_msgbus_master ON ITS OWN (TOPLEVEL=pipe7_msgbus_master) and checks, byte by
byte, what it puts on M2P_MessageBus for each request kind - the command opcode chosen by its
cmd_of() function, the 12-bit address split, the data byte - and how it completes:

  * read            -> {MB_READ, Addr[11:8]}, Addr[7:0]; then waits for {READ_COMPLETION} +
                       data on P2M and returns that data (rsp_is_read=1);
  * uncommitted wr  -> {MB_WRITE_UNCOMMIT, Addr[11:8]}, Addr[7:0], Data; completes on framing;
  * committed wr    -> {MB_WRITE_COMMIT, Addr[11:8]}, Addr[7:0], Data; completes on {WRITE_ACK}.

The bridge-level tests (fcov, mgmt) issue these requests but never look at the M2P bytes, so
the opcode selection had no checker. Control plane only, no trace. `make msgbus-framing`.
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly

# ucie2_pipe7_pkg message-bus opcodes
MB_WRITE_UNCOMMIT, MB_WRITE_COMMIT, MB_READ = 0x1, 0x2, 0x3
MB_READ_COMPLETION, MB_WRITE_ACK = 0x4, 0x5


def _i(handle):
    return int(handle.value)


async def _issue(dut, write, committed, addr, wdata):
    await RisingEdge(dut.pclk)
    assert _i(dut.req_ready) == 1, "master not idle"
    dut.req_write.value = write
    dut.req_committed.value = committed
    dut.req_addr.value = addr
    dut.req_wdata.value = wdata
    dut.req_valid.value = 1
    await RisingEdge(dut.pclk)
    dut.req_valid.value = 0


async def _m2p_bytes(dut, n):
    """The next n M2P bytes, one per pclk, starting with the cycle after the request."""
    out = []
    for _ in range(n):
        await ReadOnly()
        out.append(_i(dut.m2p))
        await RisingEdge(dut.pclk)
    return out


async def _await_rsp(dut, limit=20):
    for _ in range(limit):
        await ReadOnly()
        if _i(dut.rsp_valid):
            return _i(dut.rsp_is_read), _i(dut.rsp_rdata), _i(dut.rsp_error)
        await RisingEdge(dut.pclk)
    raise AssertionError("no rsp_valid")


@cocotb.test()
async def msgbus_framing(dut):
    cocotb.start_soon(Clock(dut.pclk, 2, units="ns").start())
    for name in ("req_valid", "req_write", "req_committed", "req_addr", "req_wdata", "p2m"):
        getattr(dut, name).value = 0
    dut.reset_n.value = 0
    for _ in range(4):
        await RisingEdge(dut.pclk)
    dut.reset_n.value = 1
    await RisingEdge(dut.pclk)

    # read: 2 M2P bytes, then READ_COMPLETION + data on P2M
    await _issue(dut, write=0, committed=0, addr=0x4A7, wdata=0xEE)
    got = await _m2p_bytes(dut, 2)
    assert got == [(MB_READ << 4) | 0x4, 0xA7], f"read framing {[hex(b) for b in got]}"
    dut.p2m.value = MB_READ_COMPLETION << 4
    await RisingEdge(dut.pclk)
    dut.p2m.value = 0x96
    await RisingEdge(dut.pclk)
    dut.p2m.value = 0
    is_read, rdata, err = await _await_rsp(dut)
    assert (is_read, rdata, err) == (1, 0x96, 0), f"read response {(is_read, hex(rdata), err)}"
    dut._log.info("read: {MB_READ,4} A7 framed, completion data 0x96 returned: OK")

    # uncommitted write: 3 M2P bytes, completes on framing (no P2M response)
    await _issue(dut, write=1, committed=0, addr=0x25C, wdata=0x5A)
    got = await _m2p_bytes(dut, 3)
    assert got == [(MB_WRITE_UNCOMMIT << 4) | 0x2, 0x5C, 0x5A], \
        f"uncommitted-write framing {[hex(b) for b in got]}"
    is_read, _rd, err = await _await_rsp(dut)
    assert (is_read, err) == (0, 0)
    dut._log.info("uncommitted write: {MB_WRITE_UNCOMMIT,2} 5C 5A framed, completed: OK")

    # committed write: 3 M2P bytes, completes on WRITE_ACK
    await RisingEdge(dut.pclk)
    await _issue(dut, write=1, committed=1, addr=0x913, wdata=0x3C)
    got = await _m2p_bytes(dut, 3)
    assert got == [(MB_WRITE_COMMIT << 4) | 0x9, 0x13, 0x3C], \
        f"committed-write framing {[hex(b) for b in got]}"
    await ReadOnly()
    assert _i(dut.rsp_valid) == 0, "committed write completed before WRITE_ACK"
    await RisingEdge(dut.pclk)
    dut.p2m.value = MB_WRITE_ACK << 4
    await RisingEdge(dut.pclk)
    dut.p2m.value = 0
    is_read, _rd, err = await _await_rsp(dut)
    assert (is_read, err) == (0, 0)
    dut._log.info("committed write: {MB_WRITE_COMMIT,9} 13 3C framed, completed on WRITE_ACK: OK")
