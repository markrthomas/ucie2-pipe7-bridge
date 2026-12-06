#!/usr/bin/env python3
"""Summarise a Verilator ``coverage.dat`` into an RTL line-coverage report.

Phase F increment 2 (see ``docs/phase_f_env_enhancements.md``). Consumes the
``--coverage-line`` datafile(s) written by ``make coverage`` - one per directed
PyUVM test it runs (round-trip, fcov, the Phase I control/error/Gen6/mgmt tests
and the four B2B configs) - merges them, and prints a per-file table, a per-test
contribution table and any waived points (``--waivers``), plus the banner::

    [COV] line=NN.N%
    [COV] branch=NN.N%      (informational, not gated; omitted if no such points)

Verilator's ``--coverage-line`` emits both ``v_line`` and ``v_branch`` points,
and one point *per instance* of a module. This tool reports **line** coverage
the usual way: points are merged by ``(file, line)`` and a line counts as
covered when any instance hit it. Branch points are summarised separately and
are NOT part of the ``[COV] line=`` number.

Only files under the RTL directory are scored (``--rtl-dir``), so testbench or
library code can never inflate the number.

The floor is **advisory** by default (report only, always exit 0). Pass
``--min NN`` to make it a hard gate once a baseline is agreed.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict

# Verilator's coverage.dat record: C '<\x01key\x02value...>' <count>
FIELD_SEP = "\x01"
KV_SEP = "\x02"


def parse(dat_path):
    """Yield (fields_dict, count) for every coverage point in *dat_path*."""
    with open(dat_path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.rstrip("\n")
            if not line.startswith("C "):
                continue  # header / comment
            body = line[2:].strip()
            if not body.startswith("'"):
                continue
            end = body.rfind("'")
            if end <= 0:
                continue
            payload, tail = body[1:end], body[end + 1:].strip()
            try:
                count = int(tail)
            except ValueError:
                continue
            fields = {}
            for chunk in payload.split(FIELD_SEP):
                if KV_SEP in chunk:
                    key, val = chunk.split(KV_SEP, 1)
                    fields[key] = val
            yield fields, count


def collect(dat_path, rtl_dir):
    """Merge points by (file, line). Returns (line_map, branch_map)."""
    rtl_dir = os.path.abspath(rtl_dir)
    lines = defaultdict(int)     # (file, line) -> max hit count
    branches = defaultdict(int)
    for fields, count in parse(dat_path):
        page = fields.get("page", "")
        src = fields.get("f") or fields.get("filename")
        lineno = fields.get("l")
        if not src or not lineno:
            continue
        src = os.path.abspath(src)
        if os.path.commonpath([src, rtl_dir]) != rtl_dir:
            continue  # score RTL only
        try:
            key = (src, int(lineno))
        except ValueError:
            continue
        if page.startswith("v_line"):
            lines[key] = max(lines[key], count)
        elif page.startswith("v_branch"):
            branches[key] = max(branches[key], count)
    return lines, branches


def per_file(points):
    """(file -> (covered, total)) plus the overall (covered, total)."""
    tally = defaultdict(lambda: [0, 0])
    for (src, _lineno), count in points.items():
        tally[src][1] += 1
        if count > 0:
            tally[src][0] += 1
    covered = sum(v[0] for v in tally.values())
    total = sum(v[1] for v in tally.values())
    return tally, covered, total


def pct(covered, total):
    return 100.0 * covered / total if total else 0.0


def label_of(dat_path):
    """Test name for a datafile: its stem (make coverage writes <test>.dat)."""
    return os.path.splitext(os.path.basename(dat_path))[0]


def merge(maps):
    """Union of per-run point maps: a point's count is its max over the runs."""
    out = defaultdict(int)
    for m in maps:
        for key, count in m.items():
            out[key] = max(out[key], count)
    return out


def load_waivers(path):
    """{(basename, line): reason} from a waiver file ('file:line  reason'; # comments)."""
    out = {}
    if not path:
        return out
    with open(path, encoding="utf-8") as fh:
        for n, raw in enumerate(fh, 1):
            text = raw.split("#", 1)[0].strip() if raw.lstrip().startswith("#") else raw.strip()
            if not text:
                continue
            loc, _, reason = text.partition(" ")
            fname, _, line = loc.rpartition(":")
            if not fname or not line.isdigit() or not reason.strip():
                raise SystemExit(f"[COV] ERROR: {path}:{n}: expected '<file>:<line>  <reason>'")
            out[(fname, int(line))] = reason.strip()
    return out


def apply_waivers(lines, waivers):
    """Drop waived, still-uncovered points. Returns (lines, applied, stale)."""
    applied, stale = [], []
    by_base = {(os.path.basename(src), ln): (src, ln) for (src, ln) in lines}
    for key, reason in sorted(waivers.items()):
        full = by_base.get(key)
        if full is None:
            stale.append((key, "no such coverage point"))
        elif lines[full] > 0:
            stale.append((key, "point is hit - waiver not needed"))
        else:
            applied.append((key, reason))
    keep = {k: v for k, v in lines.items()
            if not ((os.path.basename(k[0]), k[1]) in dict(applied))}
    return keep, applied, stale


def render(dat_paths, rtl_dir, uncovered_limit, waivers=None):
    runs = [(label_of(p),) + collect(p, rtl_dir) for p in dat_paths]
    raw_lines = merge(r[1] for r in runs)
    branches = merge(r[2] for r in runs)
    _, raw_covered, raw_total = per_file(raw_lines)
    lines, applied, stale = apply_waivers(raw_lines, waivers or {})
    tally, covered, total = per_file(lines)
    _, br_covered, br_total = per_file(branches)

    out = []
    out.append(f"Verilator line coverage — {len(runs)} directed PyUVM test(s), merged (make coverage)")
    out.append("datafile(s): " + ", ".join(dat_paths))
    out.append("")
    if len(runs) > 1:
        # what each test hits on its own, and the lines no other test reaches (its unique contribution)
        hit_by = {lab: {k for k, v in lm.items() if v > 0} for lab, lm, _ in runs}
        out.append(f"{'test':<22} {'lines hit':>10} {'of total':>9} {'only this test':>15}")
        out.append("-" * 59)
        for lab, _lm, _bm in runs:
            others = set().union(*(h for l2, h in hit_by.items() if l2 != lab))
            mine = hit_by[lab]
            out.append(f"{lab:<22} {len(mine):>10} {pct(len(mine), total):>8.1f}% "
                       f"{len(mine - others):>15}")
        out.append("")
    out.append(f"{'file':<34} {'covered':>8} {'total':>7} {'line%':>7}")
    out.append("-" * 59)
    for src in sorted(tally):
        cov, tot = tally[src]
        out.append(f"{os.path.basename(src):<34} {cov:>8} {tot:>7} {pct(cov, tot):>6.1f}%")
    out.append("-" * 59)
    out.append(f"{'TOTAL':<34} {covered:>8} {total:>7} {pct(covered, total):>6.1f}%")
    out.append("")
    out.append(f"branch points (informational, not gated): "
               f"{br_covered}/{br_total} = {pct(br_covered, br_total):.1f}%")

    if applied or stale:
        out.append("")
        out.append(f"waived (excluded from covered and total; unwaived: {raw_covered}/{raw_total} = "
                   f"{pct(raw_covered, raw_total):.1f}%):")
        for (fname, ln), reason in applied:
            out.append(f"  {fname}:{ln}  {reason}")
        for (fname, ln), why in stale:
            out.append(f"  NOT APPLIED {fname}:{ln}  ({why})")

    uncovered = sorted(k for k, v in lines.items() if v == 0)
    if uncovered:
        out.append("")
        out.append(f"uncovered lines ({len(uncovered)}):")
        for src, lineno in uncovered[:uncovered_limit]:
            out.append(f"  {os.path.basename(src)}:{lineno}")
        if len(uncovered) > uncovered_limit:
            out.append(f"  ... {len(uncovered) - uncovered_limit} more")
    return "\n".join(out), covered, total, br_covered, br_total, len(applied), stale


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("datafiles", nargs="+", metavar="datafile",
                    help="Verilator coverage.dat file(s); several are merged (union by file:line)")
    ap.add_argument("--rtl-dir", default="rtl", help="only score sources under here")
    ap.add_argument("--report", help="also write the text report here")
    ap.add_argument("--min", type=float, default=None,
                    help="fail (exit 1) below this line%%; omit = advisory only")
    ap.add_argument("--uncovered-limit", type=int, default=40)
    ap.add_argument("--waivers", help="waiver file ('<file>:<line>  <reason>' per line)")
    args = ap.parse_args(argv)

    missing = [p for p in args.datafiles if not os.path.isfile(p)]
    if missing:
        print(f"[COV] ERROR: no coverage datafile at {', '.join(missing)}", file=sys.stderr)
        return 2

    text, covered, total, br_covered, br_total, n_waived, stale = render(
        args.datafiles, args.rtl_dir, args.uncovered_limit, load_waivers(args.waivers))
    if total == 0:
        print("[COV] ERROR: no RTL line-coverage points found "
              f"(rtl-dir={args.rtl_dir})", file=sys.stderr)
        return 2
    print(text)
    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print(f"\n[COV] report: {args.report}")

    value = pct(covered, total)
    for (fname, ln), why in stale:
        print(f"[COV] WARNING: waiver {fname}:{ln} not applied ({why}) - remove it from the waiver file")
    waived = f"; {n_waived} waived, unwaived {covered}/{total + n_waived} = " \
             f"{pct(covered, total + n_waived):.1f}%" if n_waived else ""
    print(f"[COV] line={value:.1f}% ({covered}/{total} RTL lines{waived})")
    # Branch points are reported ALONGSIDE, never folded into the gated line %.
    # Phase G increment 1 records this as `coverage_branch_pct` in the metrics
    # store; omitted entirely when the datafile carries no branch points, so a
    # missing signal is never rendered as 0%.
    if br_total:
        print(f"[COV] branch={pct(br_covered, br_total):.1f}% "
              f"({br_covered}/{br_total} RTL branch points, informational — "
              f"not gated)")
    if args.min is None:
        print("[COV] floor: advisory (report only) — no threshold enforced")
        return 0
    if value + 1e-9 < args.min:
        print(f"[COV] FAIL: line={value:.1f}% < floor {args.min:.1f}%")
        return 1
    print(f"[COV] PASS: line={value:.1f}% >= floor {args.min:.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
