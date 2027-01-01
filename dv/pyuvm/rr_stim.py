"""Random-regression stimulus knobs (dv/random README B2/B3), PyUVM-only.

All knobs come from RR_* env vars set by dv/random/rr.py; with none set (every other test, the gate, trace_compare)
every hook is a no-op and the fixed driver-led schedule is byte-identical to before. Each hook draws from its OWN
random.Random(seed-derived) instance so the schedule is a pure function of (seed, knobs), independent of cocotb's
RNG and of simulation order -> deterministic per seed.
"""
import os
import random


def _knob(name):
    return int(os.environ.get(name, "0") or 0)


def _rng(salt):
    return random.Random((_knob("RR_SEED") << 8) ^ salt)


def gap_schedule(n):
    """B2: per-flit (gap_cycles, mode) before driving flit i. mode 0: lp_valid=0, 1: lp_irdy=0 (valid+data held),
    2: both low. RR_GAP_PCT = % of flits preceded by a gap, RR_GAP_MAX = max gap length (lclk cycles)."""
    pct, mx = _knob("RR_GAP_PCT"), _knob("RR_GAP_MAX")
    if not pct or not mx:
        return [(0, 0)] * n
    r = _rng(0xB2)
    out = []
    for _ in range(n):
        g = r.randint(1, mx) if r.randrange(100) < pct else 0
        out.append((g, r.randrange(3)))
    return out


def rx_bubbles():
    """B3: generator of idle pclk cycles the PHY model inserts after presenting each received word (rx_valid
    bubbles; words are queued, never dropped, order kept). RR_RXB_PCT / RR_RXB_MAX."""
    pct, mx = _knob("RR_RXB_PCT"), _knob("RR_RXB_MAX")
    r = _rng(0xB3)
    while True:
        yield r.randint(1, mx) if pct and mx and r.randrange(100) < pct else 0


def ack_delays():
    """B3: generator of extra lclk cycles the FDI stall-handshake responder waits before lp_stallack.
    RR_ACK_DLY = max delay (0 = as before)."""
    mx = _knob("RR_ACK_DLY")
    r = _rng(0xB4)
    while True:
        yield r.randint(0, mx) if mx else 0
