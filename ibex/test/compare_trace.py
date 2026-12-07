#!/usr/bin/env python3
"""Lockstep comparison of an Ibex instruction trace against a Spike commit log (week 6).

    compare_trace.py ELF IBEX_TRACE SPIKE_LOG [--expect-fusion yes|no|any]

Both runs execute the same ELF. From the first commit at body_start to the first at end_test, every Ibex
retirement must match Spike's next commit in PC, instruction word, register writes (x1..x31) and store
address/data. Two cases are allowed to differ, and are checked rather than skipped:

  fused pair   Ibex retires one instruction at PC p whose word differs from Spike's at p (the IF stage
               synthesised sh{k}add or l{w,bu}.idx). It must stand for Spike's next two commits: Spike's
               first writes the same register that both write, Ibex's write equals Spike's second
               write, and Ibex's next PC is Spike's third commit. So no architectural state differs
               after the pair, including the dead intermediate value.
  trap         Ibex logs an instruction that raised an exception (the tracer marks it '-->'; Spike logs
               nothing for it) and the next Ibex PC is the trap vector; the handler's own commits are
               compared as usual.

Lines with a PC inside irq_handler..irq_handler_end are dropped on the Ibex side (timer interrupts
exist only on Ibex; the handler preserves all registers, which the comparison then confirms).
Exit status 0 on a full match; prints counts of compared commits, fused pairs by kind, traps, and IRQs.
"""
import argparse
import re
import subprocess
import sys
from collections import Counter

ROOT = __file__.rsplit("/ibex/test/", 1)[0]
NM = f"{ROOT}/toolchain/rv32imc/bin/riscv32-unknown-elf-nm"


def symbols(elf):
    out = subprocess.run([NM, elf], capture_output=True, text=True, check=True).stdout
    return {l.split()[2]: int(l.split()[0], 16) for l in out.splitlines() if len(l.split()) == 3}


RE_IW = re.compile(r"\bx(\d+)=0x([0-9a-f]+)")
RE_IST = re.compile(r"PA:0x([0-9a-f]+) store:0x([0-9a-f]+)")
RE_SW = re.compile(r"\bx(\d+)\s+0x([0-9a-f]+)")
RE_SST = re.compile(r"\bmem 0x([0-9a-f]+) 0x([0-9a-f]+)")


def ibex_trace(path):
    """-> [(pc, insn, mnemonic, {reg: val}, store or None)]"""
    out = []
    with open(path) as f:
        next(f)
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 5:
                continue
            pc, insn, mnem = int(p[2], 16), int(p[3], 16), p[4]
            rest = "\t".join(p[5:])
            w = {int(r): int(v, 16) for r, v in RE_IW.findall(rest) if int(r) != 0}
            st = RE_IST.search(rest)
            out.append((pc, insn, mnem, w, (int(st.group(1), 16), int(st.group(2), 16)) if st else None))
    return out


def spike_log(path):
    out = []
    with open(path) as f:
        for line in f:
            m = re.match(r"core\s+\d+: \d+ 0x([0-9a-f]+) \(0x([0-9a-f]+)\)(.*)", line)
            if not m:
                continue
            rest = m.group(3)
            st = RE_SST.search(rest)
            if st:   # a store: "mem ADDR DATA"; the data is printed at the access width
                store = (int(st.group(1), 16), int(st.group(2), 16), len(st.group(2)))
                w = {}
            else:
                store = None
                w = {int(r): int(v, 16) for r, v in RE_SW.findall(rest) if int(r) != 0}
            out.append((int(m.group(1), 16), int(m.group(2), 16), w, store))
    return out


def window(seq, start, end):
    i0 = next(i for i, e in enumerate(seq) if e[0] == start)
    i1 = next((i for i in range(i0, len(seq)) if seq[i][0] == end), len(seq))
    return seq[i0:i1]


FUSED = {"sh1add", "sh2add", "sh3add", "lw.idx", "lbu.idx"}


def is_move(w):
    """add with an x0 operand (mv, c.mv): the rewriter leaves these alone, so fusion must too."""
    if w & 3 == 3:
        return (w & 0x7f) == 0x33 and (w >> 12) & 7 == 0 and w >> 25 == 0 and 0 in ((w >> 15) & 31, (w >> 20) & 31)
    return (w & 0xf003) == 0x8002 and (w >> 2) & 31 != 0          # c.mv rd, rs2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("elf")
    ap.add_argument("ibex")
    ap.add_argument("spike")
    ap.add_argument("--expect-fusion", choices=["yes", "no", "any"], default="any")
    a = ap.parse_args()
    sym = symbols(a.elf)
    vec, h0, h1 = sym["vec"], sym["irq_handler"], sym["irq_handler_end"]
    ib_all = ibex_trace(a.ibex)
    irqs = sum(1 for e in ib_all if e[0] == h0)
    # the handler and its vector-table jump (mtvec vectored: timer = cause 7 at vec + 0x1c)
    ib = [e for e in ib_all if not (h0 <= e[0] <= h1 or e[0] == vec + 0x1c)]
    ib = window(ib, sym["body_start"], sym["end_test"])
    sp = window(spike_log(a.spike), sym["body_start"], sym["end_test"])

    i = j = 0
    fused, traps, compared = Counter(), 0, 0
    def fail(msg):
        print(f"MISMATCH at ibex[{i}] / spike[{j}]: {msg}")
        for k in range(max(0, i - 3), min(len(ib), i + 3)):
            print(f"  ibex  {ib[k][0]:08x} {ib[k][1]:08x} {ib[k][2]:8s} {ib[k][3]} {ib[k][4]}")
        for k in range(max(0, j - 3), min(len(sp), j + 4)):
            print(f"  spike {sp[k][0]:08x} {sp[k][1]:08x} {sp[k][2]} {sp[k][3]}")
        sys.exit(1)

    def is_trap(k):
        return k + 1 < len(ib) and ib[k][2].startswith("-->") and ib[k + 1][0] == vec

    def same_store(ist, sst):
        if ist is None or sst is None:
            return ist is None and sst is None
        mask = (1 << (4 * sst[2])) - 1
        return ist[0] == sst[0] and (ist[1] & mask) == sst[1]

    while i < len(ib) and j < len(sp):
        pc, insn, mnem, w, st = ib[i]
        spc, sinsn, sw, sst = sp[j]
        if is_trap(i):
            traps += 1; i += 1; continue
        if pc != spc:
            fail(f"pc {pc:08x} != {spc:08x}")
        if insn == sinsn:
            if w != sw:
                fail(f"register writes {w} != {sw}")
            if not same_store(st, sst):
                fail(f"store {st} != {sst}")
            i += 1; j += 1; compared += 1
            continue
        # differing instruction word at the same PC: a fused pair
        if mnem not in FUSED:
            fail(f"instruction {insn:08x} ({mnem}) != {sinsn:08x}")
        if a.expect_fusion == "no":
            fail("fused pair in a configuration without fusion")
        if j + 1 >= len(sp):
            fail("fused pair at the end of Spike's log")
        (_, w1, sw1, _), (_, w2, sw2, sst2) = sp[j], sp[j + 1]
        if is_move(w1) or is_move(w2):
            fail(f"fused a pair containing a move ({w1:08x} ; {w2:08x})")
        if len(w) != 1 or set(sw1) != set(w) or w != sw2:
            fail(f"fused writes {w} vs spike pair {sw1} then {sw2}")
        # where Ibex goes next; an instruction that traps right after the pair counts as going to vec
        nxt_i = (vec if is_trap(i + 1) else ib[i + 1][0]) if i + 1 < len(ib) else None
        nxt_s = sp[j + 2][0] if j + 2 < len(sp) else None
        if nxt_i != nxt_s:
            fail(f"after fused pair ibex continues at {nxt_i} but spike at {nxt_s}")
        fused[mnem] += 1; compared += 2
        i += 1; j += 2
    if i != len(ib) or j != len(sp):
        fail(f"length: ibex {i}/{len(ib)}, spike {j}/{len(sp)}")
    if a.expect_fusion == "yes" and not fused:
        print("FAIL: fusion expected but no pair fused"); sys.exit(1)
    nf = sum(fused.values())
    print(f"OK: {compared} Spike commits matched, {nf} fused pairs "
          f"({', '.join(f'{k} {v}' for k, v in sorted(fused.items())) or 'none'}), {traps} traps, {irqs} irqs")


if __name__ == "__main__":
    main()
