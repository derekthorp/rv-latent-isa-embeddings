#!/usr/bin/env python3
"""What would a looser filter buy? An upper bound on fused instructions that may take more than one cycle
and produce more than one result (2026-11-24, after the project review).

The week-4 filter keeps a window only if it can become ONE instruction with ONE result in the time of a
single instruction. This script drops that and asks the datapath directly: for every run of 2..K adjacent
instructions inside a basic block of the 38 Embench builds (as they run on Ibex), what is the fewest cycles
Ibex "small" could execute the run in as one multi-cycle macro-instruction, given what it has per cycle?

  one ALU operation     a shift by 1..3 feeding an add counts as one (the Zba pre-shift); an add that only forms
                        the address of the next load/store (offset 0) is done by that access's own address add
  one memory access     a load or store occupies the port for two cycles (measured: 2.0-2.3 cycles each)
  one register write    per cycle (a load writes in its second cycle); a value overwritten later in the run is
                        never written
  two register reads    per cycle
  order                 a value is usable the cycle after it is produced; memory accesses keep program order

The schedule search is exhaustive per run (cached by shape). A run's saving is its instructions' nominal cost
(1 per ALU instruction, 2 per load or store) minus the best schedule; runs are chosen per block without overlap
to maximise cycles saved (dynamic programming), weighted by the block's execution count from the per-PC
profile, and reported as % of the build's measured cycles. Nothing is said about encoding (a `32-bit` variant
keeps only runs that name at most three registers and whose immediates fit), decoding, area or timing: it is
the ceiling the datapath sets, not a design.

Rows: the hardware assumed (as built; a second register write port; a separate address adder; both).
Columns: K (run length) and how much longer than a single instruction the macro-instruction may take.
Output: learned/out/multicycle_bound.tsv, multicycle_shapes.tsv and a printed summary.
"""
import glob
import itertools
import os
import statistics as st
import sys
from collections import defaultdict
from functools import lru_cache

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, f"{ROOT}/learned")
import candidate_scan as cs

PROF = f"{ROOT}/ibex/build/profile/base-L0-x0"; ELFS = f"{ROOT}/ibex/build/embench/base-L0"
ALU = {"add", "sub", "and", "or", "xor", "sll", "srl", "sra", "slt", "sltu", "addi", "andi", "ori", "xori", "slli", "srli",
       "srai", "slti", "sltiu", "lui", "auipc", "c.addi16sp", "c.addi4spn"}
LOADS = {"lw", "lh", "lb", "lbu", "lhu"}; STORES = {"sw", "sh", "sb"}
HW = [("as built", 1, False), ("+ second write port", 2, False), ("+ separate address adder", 1, True), ("+ both", 2, True)]


def reg(s):
    return s if s.startswith("x") and s[1:].isdigit() and s != "x0" else None


def parse(ins):
    """-> (kind, dst, srcs, off, shamt, data) or None for anything that cannot be part of a run."""
    _, mn, o, _ = ins
    try:
        if mn in LOADS:
            off, base = cs.mem(o[1]); return ("load", reg(o[0]), (reg(base),), off, None, None)
        if mn in STORES:
            off, base = cs.mem(o[1]); return ("store", None, (reg(base), reg(o[0])), off, None, None)
        if mn in ("lui", "auipc"): return ("alu", reg(o[0]), (), cs.imm(o[1]) or 1, None, mn)
        if mn == "c.addi16sp": return ("alu", "x2", ("x2",), cs.imm(o[-1]), None, "addi")
        if mn == "c.addi4spn": return ("alu", reg(o[0]), ("x2",), cs.imm(o[-1]), None, "addi")
        if mn in ALU:
            if mn.endswith("i") or mn in ("slti", "sltiu"):
                return ("alu", reg(o[0]), (reg(o[1]),), cs.imm(o[2]), cs.imm(o[2]) if mn == "slli" else None, mn)
            return ("alu", reg(o[0]), (reg(o[1]), reg(o[2])), 0, None, mn)
    except (IndexError, TypeError, ValueError):
        return None
    return None


def signature(run):
    """Shape of a run with registers renamed by first appearance: what the schedule depends on."""
    names = {}
    def r(x):
        if x is None: return None
        if x not in names: names[x] = len(names)
        return names[x]
    sig = []
    for kind, dst, srcs, off, sh, mn in run:
        s = tuple(r(x) for x in srcs)
        sig.append((kind, s, r(dst), (off or 0) != 0 if kind != "alu" else False, sh in (1, 2, 3), mn == "add"))
    return tuple(sig)


@lru_cache(maxsize=None)
def best(sig, wports, sep):
    """Fewest cycles for the run under the per-cycle resources -> (makespan, register writes that remain)."""
    n = len(sig)
    kind = [s[0] for s in sig]; srcs = [s[1] for s in sig]; dst = [s[2] for s in sig]
    off = [s[3] for s in sig]; presh = [s[4] for s in sig]; isadd = [s[5] for s in sig]
    writer = [{} for _ in range(n)]          # for each instruction: source register -> index of its producer in the run
    last = {}
    for i in range(n):
        for r in srcs[i]:
            if r is not None and r in last: writer[i][r] = last[r]
        if dst[i] is not None: last[dst[i]] = i
    elided = [dst[i] is None or any(dst[j] == dst[i] for j in range(i + 1, n)) for i in range(n)]
    def share(i, j):                         # i's result consumed by j inside one cycle
        if kind[i] != "alu" or dst[i] is None: return False
        if kind[j] == "alu": return presh[i] and isadd[j] and dst[i] in srcs[j]
        return (isadd[i] or presh[i]) and srcs[j][0] == dst[i] and not off[j]      # address formed by the access
    cost = [1 if k == "alu" else 2 for k in kind]
    base = sum(cost)
    for span in range(max(cost), base + 1):
        for start in itertools.product(range(1, span + 1), repeat=n):
            fin = [start[i] + cost[i] - 1 for i in range(n)]
            if max(fin) != span: continue
            ok = True
            for j in range(n):                       # a value is usable the cycle after it is produced
                for r, i in writer[j].items():
                    if not (start[j] > fin[i] or (start[j] == start[i] and share(i, j))): ok = False; break
                if not ok: break
            if not ok: continue
            for i in range(n):                       # a later write must not land before an earlier read of the old value
                for j in range(i + 1, n):
                    if dst[j] is not None and dst[j] in srcs[i] and writer[i].get(dst[j]) is None and fin[j] < start[i]: ok = False
            mem = [i for i in range(n) if kind[i] != "alu"]
            for a, b in zip(mem, mem[1:]):
                if start[b] < start[a] + 2: ok = False
            if not ok: continue
            for c in range(1, span + 1):
                here = [i for i in range(n) if start[i] == c]
                if sum(1 for i in range(n) if not elided[i] and fin[i] == c) > wports: ok = False; break
                # ALU: chains that share a cycle count once; an access with offset 0 and no chain needs no adder
                chains = []
                for i in here:
                    for ch in chains:
                        if any(share(k, i) or share(i, k) for k in ch): ch.append(i); break
                    else: chains.append([i])
                units = 0
                for ch in chains:
                    has_mem = any(kind[i] != "alu" for i in ch); has_alu = any(kind[i] == "alu" for i in ch)
                    if has_mem and (sep or (not has_alu and not any(off[i] for i in ch))): continue
                    units += 1
                if units > 1: ok = False; break
                # register-file reads this cycle: values not produced inside the run (those are forwarded)
                if len({r for i in here for r in srcs[i] if r is not None and r not in writer[i]}) > 2: ok = False; break
            if ok: return span, sum(1 for e in elided if not e)
    return base, sum(1 for e in elided if not e)


def enc32(run):
    regs = {x for _, d, s, _, _, _ in run for x in (d,) + tuple(s) if x is not None}
    bits = 0
    for kind, _, _, off, _, mn in run:
        v = off or 0
        if mn in ("lui", "auipc"): bits += 20
        elif v: bits += max(1, abs(int(v))).bit_length() + 1
    return len(regs) <= 3 and bits <= 32 - 7 - 3 - 5 * len(regs)


def load_profile(path):
    n, cyc = defaultdict(int), defaultdict(int)
    with open(path) as f:
        f.readline(); f.readline()
        for line in f:
            p = line.split("\t"); n[int(p[0], 16)] += int(p[3]); cyc[int(p[0], 16)] += int(p[4])
    return n, cyc


def blocks_of(ins, cnt):
    out, cur = [], []
    for i in ins:
        c = cnt.get(i[0], 0)
        if cur and (c != cnt.get(cur[-1][0], 0) or i[0] != cur[-1][0] + cur[-1][3]): out.append(cur); cur = []
        if c == 0: continue
        cur.append(i)
    if cur: out.append(cur)
    return out


def main():
    KS = (2, 3, 4); EXTRA = (0, 1, 2, 99)
    variants = [(hw, k, x, e) for hw in range(len(HW)) for k in KS for x in EXTRA for e in (False, True)]
    variants.append(("filter", 4, 0, False))            # today's rule: one result, no slower than one instruction
    res = {v: [] for v in variants}; shapes = defaultdict(lambda: [0.0, 0])
    for pf in sorted(glob.glob(f"{PROF}/*/*.tsv")):
        opt, prog = pf.split("/")[-2], os.path.basename(pf)[:-4]
        ins = cs.disasm(f"{ELFS}/{opt}/{prog}.elf"); cnt, cyc = load_profile(pf); total = sum(cyc.values())
        saved = {v: 0.0 for v in variants}
        for blk in blocks_of(ins, cnt):
            p = [parse(i) for i in blk]; w = cnt[blk[0][0]]; n = len(p)
            runs = {}                                    # (i, g) -> (sig, nominal cost, single-instruction time, fits 32 bits)
            for i in range(n):
                for g in range(2, 5):
                    if i + g > n or any(x is None for x in p[i:i + g]): break
                    run = p[i:i + g]
                    produced = set(); ext = set()
                    for _, d_, s_, _, _, _ in run:
                        ext |= {x for x in s_ if x is not None and x not in produced}
                        if d_ is not None: produced.add(d_)
                    runs[(i, g)] = (signature(run), sum(1 if x[0] == "alu" else 2 for x in run), 2 if any(x[0] != "alu" for x in run) else 1, enc32(run), len(ext))
            if not runs: continue
            for v in variants:
                hw, K, X, E = v
                wp, sep = (1, False) if hw == "filter" else HW[hw][1:]
                dp = [0] * (n + 1); pick = [None] * (n + 1)
                for i in range(n - 1, -1, -1):
                    dp[i] = dp[i + 1]
                    for g in range(2, K + 1):
                        r = runs.get((i, g))
                        if r is None: continue
                        sig, cost, single, fits, n_ext = r
                        if E and not fits: continue
                        span, writes = best(sig, wp, sep)
                        # today's rule: one result, one memory access, two register sources, one 32-bit encoding
                        if span - single > X or (hw == "filter" and (writes > 1 or n_ext > 2 or not fits or sum(1 for s in sig if s[0] != "alu") > 1)): continue
                        gain = cost - span
                        if gain > 0 and gain + dp[i + g] > dp[i]: dp[i] = gain + dp[i + g]; pick[i] = (g, gain, cost, span)
                saved[v] += w * dp[0]
                if v in ((0, 4, 99, False), (3, 4, 99, False), (0, 4, 99, True)):   # which shapes carry the bound: as built, with both additions, and as built under a 32-bit encoding
                    i = 0
                    while i < n:
                        if pick[i] and dp[i] != dp[i + 1]:
                            g, gain, cost, span = pick[i]
                            key = (v[0] if not v[3] else 9, " ; ".join(x[1] for x in blk[i:i + g]), cost, span)
                            shapes[key][0] += 100 * w * gain / total / 38; shapes[key][1] += 1; i += g
                        else: i += 1
        for v in variants: res[v].append(100 * saved[v] / total)
        print(f"{opt} {prog}", flush=True, file=sys.stderr)
    n = len(next(iter(res.values())))
    lines = ["hardware\tencoding\tK\textra_cycles\tmean_pct_cycles\tmedian_pct\tmax_pct"]
    print(f"\n{n} Embench builds; % of measured cycles saved, mean over builds (upper bound)")
    print(f"today's filter (one result, one memory access, as fast as one instruction), runs up to 4: {st.mean(res[('filter', 4, 0, False)]):.2f}%")
    lines.append(f"today's filter\tany\t4\t0\t{st.mean(res[('filter', 4, 0, False)]):.3f}\t{st.median(res[('filter', 4, 0, False)]):.3f}\t{max(res[('filter', 4, 0, False)]):.3f}")
    for e in (False, True):
        print(f"\n-- {'one 32-bit encoding (at most three registers, immediates fit)' if e else 'no encoding limit (decoder fusion, or a longer encoding)'}")
        print(f"{'hardware':27s} {'K':>2s} " + " ".join(f"{('+' + str(x) + ' cycle' + ('s' if x != 1 else '')) if x < 99 else 'any length':>11s}" for x in EXTRA))
        for hw in range(len(HW)):
            for k in KS:
                print(f"{HW[hw][0]:27s} {k:2d} " + " ".join(f"{st.mean(res[(hw, k, x, e)]):10.2f}%" for x in EXTRA))
                for x in EXTRA:
                    v = res[(hw, k, x, e)]
                    lines.append(f"{HW[hw][0]}\t{'32-bit' if e else 'none'}\t{k}\t{x}\t{st.mean(v):.3f}\t{st.median(v):.3f}\t{max(v):.3f}")
    open(f"{ROOT}/learned/out/multicycle_bound.tsv", "w").write("\n".join(lines) + "\n")
    with open(f"{ROOT}/learned/out/multicycle_shapes.tsv", "w") as f:
        f.write("hardware\tmnemonics\tcycles_separate\tcycles_fused\tmean_pct_cycles\tstatic_sites\n")
        for (hw, k, cost, span), (pct, sites) in sorted(shapes.items(), key=lambda kv: (kv[0][0], -kv[1][0])):
            f.write(f"{HW[hw][0] if hw != 9 else 'as built, one 32-bit encoding'}\t{k}\t{cost}\t{span}\t{pct:.4f}\t{sites}\n")
    for hw in (0, 3, 9):
        top = sorted(((k, v) for k, v in shapes.items() if k[0] == hw), key=lambda kv: -kv[1][0])
        label = HW[hw][0] if hw != 9 else "as built, one 32-bit encoding"
        print(f"\n-- what carries the bound, {label} (runs up to 4, any length): mean % of cycles; cycles before -> after")
        for (_, k, cost, span), (pct, sites) in top[:14]: print(f"  {pct:6.3f}%  {cost} -> {span}  {k}")
        by_span = defaultdict(float)
        for (_, k, cost, span), (pct, sites) in top: by_span[span] += pct
        print("  by length of the fused instruction (cycles): " + ", ".join(f"{sp}: {by_span[sp]:.2f}%" for sp in sorted(by_span)) + f"; total {sum(by_span.values()):.2f}%")


if __name__ == "__main__":
    main()
