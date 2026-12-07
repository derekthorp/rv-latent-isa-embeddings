#!/usr/bin/env python3
"""Held-out dynamic weight of further candidate instructions (2026-11-09, after week 6).

For each held-out baseline build (corpus/build/{embench-iot,coremark}/<opt>/<prog>.elf, 42 builds) the .text is
disassembled (objdump -M no-aliases,numeric, compressed forms expanded to their base instruction) and joined
with the Spike per-PC execution counts (corpus/counts/.../<prog>.pc.tsv). Adjacent instructions in address
order are matched against the patterns below; a match executes min(count) times and saves (length - 1)
instructions per execution. Greedy, non-overlapping per pattern, each pattern scored alone. Basic-block
boundaries and rewriter label blocking are not checked and libc counts: a candidate scan, an upper bound.
Calibration: the scan gives A1+A2 2.21% mean; the rewriter's measured retirement saving on Ibex (application
code, ibex/results/embench/a1a2-x3.tsv) is 1.72%, so read the other rows as about 1.3x high. Patterns overlap
(the scaled indexed load contains an A1 site; it saves one instruction beyond A1 per execution).

Output: learned/out/candidate_scan.tsv (pattern, mean % dynamic instructions saved over 42 builds,
suite-wide %, builds with any execution, static sites) and a printed table.
"""
import argparse
import glob
import os
import re
import subprocess
import statistics as st
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OBJDUMP = f"{ROOT}/toolchain/rv32imc/bin/riscv32-unknown-elf-objdump"
LOADS = {"lw", "lbu", "lhu", "lb", "lh"}
CEXP = {"c.add": "add", "c.sub": "sub", "c.and": "and", "c.or": "or", "c.xor": "xor"}


def disasm(elf):
    out = subprocess.run([OBJDUMP, "-d", "-M", "no-aliases,numeric", elf], capture_output=True, text=True).stdout
    ins = []
    for line in out.splitlines():
        m = re.match(r"\s*([0-9a-f]+):\s+([0-9a-f]+)\s+(\S+)\s*(.*)", line)
        if not m:
            continue
        pc, word, mn, ops = int(m.group(1), 16), m.group(2), m.group(3), m.group(4).split("#")[0].strip()
        o = [x.strip() for x in ops.split(",")] if ops else []
        # expand compressed forms to base mnemonics with three explicit operands
        if mn == "c.slli": mn, o = "slli", [o[0], o[0], o[1]]
        elif mn in ("c.srli", "c.srai", "c.andi"): mn, o = mn[2:], [o[0], o[0], o[1]]
        elif mn in CEXP: mn, o = CEXP[mn], [o[0], o[0], o[1]]
        elif mn == "c.mv": mn, o = "add", [o[0], "x0", o[1]]
        elif mn == "c.li": mn, o = "addi", [o[0], "x0", o[1]]
        elif mn == "c.addi": mn, o = "addi", [o[0], o[0], o[1]]
        elif mn in ("c.lw", "c.lwsp"): mn = "lw"
        elif mn in ("c.sw", "c.swsp"): mn = "sw"
        elif mn == "c.lui": mn = "lui"
        elif mn.startswith("c."): mn = mn  # control transfer etc.: never part of a pattern
        ins.append((pc, mn, o, len(word) // 2))
    return ins


def mem(op):
    m = re.match(r"(-?\w+)\((x\d+)\)", op)
    return (int(m.group(1), 0), m.group(2)) if m else (None, None)


def imm(s):
    try:
        return int(s, 0)
    except ValueError:
        return None


# Each pattern: (name, length, predicate over the instruction tuple list)
def p_shadd(ks):
    def f(a, b):
        if a[1] != "slli" or b[1] != "add" or imm(a[2][2]) not in ks: return False
        X = a[2][0]; D, s1, s2 = b[2]
        return D == X and X != "x0" and ((s1 == X) != (s2 == X)) and "x0" not in (s1, s2)
    return f


def p_idx(widths, offs):
    def f(a, b):
        if a[1] != "add" or b[1] not in widths: return False
        X, s1, s2 = a[2]
        off, base = mem(b[2][1])
        return X != "x0" and "x0" not in (s1, s2) and base == X and b[2][0] == X and offs(off)
    return f


def p_scaled(widths):
    def f(a, b, c):
        return p_shadd({1, 2, 3})(a, b) and c[1] in widths and mem(c[2][1]) == (0, a[2][0]) and c[2][0] == a[2][0]
    return f


def p_shift_pair(first, k1, second, k2):
    def f(a, b):
        return (a[1] == first and imm(a[2][2]) == k1 and b[1] == second and imm(b[2][2]) == k2
                and b[2][1] == a[2][0] and b[2][0] == a[2][0])
    return f


def p_notop(ops):
    def f(a, b):
        if a[1] != "xori" or imm(a[2][2]) != -1 or b[1] not in ops: return False
        X = a[2][0]; D, s1, s2 = b[2]
        return D == X and ((s1 == X) != (s2 == X))
    return f


def p_luiop(second):
    def f(a, b):
        if a[1] != "lui": return False
        X = a[2][0]
        if second == "addi":
            return b[1] == "addi" and b[2][0] == X and b[2][1] == X
        off, base = mem(b[2][1]) if len(b[2]) > 1 else (None, None)
        return b[1] in second and base == X and (b[1] in ("sw", "sh", "sb") or b[2][0] == X)
    return f


def p_auipc_addi(a, b):
    return a[1] == "auipc" and b[1] == "addi" and b[2][0] == a[2][0] and b[2][1] == a[2][0]


def p_load_op(a, b):           # lw X,off(A) ; add X,X,B  (load-op, a two-cycle fused instruction on Ibex)
    if a[1] != "lw" or b[1] not in ("add", "xor", "or", "and", "sub"): return False
    X = a[2][0]; D, s1, s2 = b[2]
    return D == X and ((s1 == X) != (s2 == X))


def p_postinc(a, b):           # lbu/lw X,0(A) ; addi A,A,k   (two results)
    if a[1] not in LOADS or b[1] != "addi": return False
    off, base = mem(a[2][1])
    # offset 0 only: a post-increment load reads at the base and then bumps it (week-7 review; the first version
    # took any offset, a quarter of its weight on Ibex)
    return off == 0 and base is not None and b[2][0] == base and b[2][1] == base and a[2][0] != base


STORES = {"sw", "sh", "sb"}


def p_poststore(a, b):         # s* Y,0(X) ; addi X,X,k   or   addi X,X,k ; s* Y,-k(X): store at the old X, one result
    if a[1] in STORES and b[1] == "addi":
        off, base = mem(a[2][1])
        return off == 0 and base not in (None, "x0") and b[2][0] == base and b[2][1] == base and a[2][0] != base
    if a[1] == "addi" and b[1] in STORES and a[2][0] == a[2][1] and a[2][0] != "x0":
        off, base = mem(b[2][1]); k = imm(a[2][2])
        return base == a[2][0] and k is not None and off == -k and b[2][0] != base
    return False


def p_mvmv(a, b):              # mv ; mv   (two results)
    return (a[1] == "add" and a[2][1] == "x0" and b[1] == "add" and b[2][1] == "x0"
            and a[2][0] != b[2][0])


PATTERNS = [
    ("A1 shift-add k1-3 (built)", 2, p_shadd({1, 2, 3}), "Zba, built"),
    ("A2 add;lw/lbu 0 (built)", 2, p_idx({"lw", "lbu"}, lambda o: o == 0), "custom-0, built"),
    ("scaled indexed load slli;add;lw/lbu 0", 3, p_scaled({"lw", "lbu", "lhu", "lh"}), "custom-0 lw.sidx: one result, AGU shift"),
    ("indexed load, other widths add;lh/lhu/lb 0", 2, p_idx({"lh", "lhu", "lb"}, lambda o: o == 0), "custom-0, free funct3 codes"),
    ("indexed load with offset add;l* off!=0", 2, p_idx(LOADS, lambda o: o not in (None, 0)), "custom-0 with imm in funct7 (7 bits)"),
    ("wide shift-add k4-31", 2, p_shadd(set(range(4, 32))), "custom-0 shNadd with shamt field"),
    ("zext.h slli16;srli16", 2, p_shift_pair("slli", 16, "srli", 16), "Zbb zext.h"),
    ("sext.h slli16;srai16", 2, p_shift_pair("slli", 16, "srai", 16), "Zbb sext.h"),
    ("sext.b slli24;srai24", 2, p_shift_pair("slli", 24, "srai", 24), "Zbb sext.b"),
    ("andn/orn xori-1;and/or", 2, p_notop({"and", "or", "xor"}), "Zbb andn/orn/xnor"),
    ("lui;addi (32-bit constant)", 2, p_luiop("addi"), "fusion only (needs 32-bit imm)"),
    ("auipc;addi (pc-relative address)", 2, p_auipc_addi, "fusion only"),
    ("lui;load/store (absolute address)", 2, p_luiop({"lw", "lbu", "lhu", "lh", "lb", "sw", "sh", "sb"}), "fusion only"),
    ("load-op lw;add/xor/or/and/sub", 2, p_load_op, "multi-cycle on Ibex (2 cycles)"),
    ("post-increment load l*;addi base", 2, p_postinc, "two results (2nd write port or 2 cycles)"),
    # added by the week-7 review: writes one register and needs one adder (the address is the old base), so it
    # passes the one-result rule the week-4 filter applied too strictly (F15 correction)
    ("store with post-increment s*;addi base", 2, p_poststore, "custom: one result, one adder; not built"),
    ("mv;mv", 2, p_mvmv, "two results"),
]


def counts(path):
    c = {}
    with open(path) as f:
        for line in f:
            p = line.split("\t")
            c[int(p[0], 16)] = int(p[2])
    return c


def total_user(path):
    return sum(counts(path).values())


HELD_OUT = ("embench-iot", "coremark")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=("heldout", "train"), default="heldout",
                    help="heldout: Embench-IoT + CoreMark (scoring only). train: the ten training libraries, "
                         "the only set a candidate may be SELECTED on (-> candidate_scan_train.tsv)")
    ap.add_argument("--root", help="scan the held-out builds of another tree with the corpus layout, e.g. "
                    "rewrite/out/clang (week 7: the same programs through Clang) -> candidate_scan_<name>.tsv")
    a = ap.parse_args()
    train = a.set == "train"
    croot = os.path.join(ROOT, a.root, "corpus") if a.root else f"{ROOT}/corpus"
    excl = set()
    if train:
        libs = sorted(d for d in os.listdir(f"{ROOT}/corpus/build") if d not in HELD_OUT)
        for line in open(f"{ROOT}/normalize/exclude.tsv"):
            if not line.startswith("#") and line.strip():
                excl.add(tuple(line.split("\t")[:2]))
    else:
        libs = list(HELD_OUT)
    builds = []
    for lib in libs:
        for elf in sorted(glob.glob(f"{croot}/build/{lib}/*/*.elf")):
            opt, prog = elf.split("/")[-2], os.path.basename(elf)[:-4]
            pc = f"{croot}/counts/{lib}/{opt}/{prog}.pc.tsv"
            if os.path.exists(pc) and (lib, prog) not in excl:
                builds.append((lib, opt, prog, elf, pc))
    res = defaultdict(list); sites = defaultdict(int); hits = defaultdict(int); saved_tot = defaultdict(int)
    bylib = defaultdict(lambda: defaultdict(list))
    grand = 0
    for lib, opt, prog, elf, pcf in builds:
        ins = disasm(elf); cnt = counts(pcf); tot = sum(cnt.values()); grand += tot
        if tot == 0:
            continue
        for name, n, f, _ in PATTERNS:
            i = saved = s = 0
            while i + n <= len(ins):
                w = ins[i:i + n]
                if all(w[k + 1][0] == w[k][0] + w[k][3] for k in range(n - 1)) and f(*w):
                    e = min(cnt.get(x[0], 0) for x in w)
                    saved += e * (n - 1); s += 1; i += n
                else:
                    i += 1
            res[name].append(100 * saved / tot); sites[name] += s; hits[name] += saved > 0; saved_tot[name] += saved
            bylib[name][lib].append(100 * saved / tot)
    if train:
        # Per-library normalisation, the week-3 primary weighting: each library is one unit (mean over its
        # builds), `lib` is the mean over libraries, `trim` drops the pattern's largest library, and a
        # pattern is robust when at least 7 libraries execute it and none carries more than 60%.
        rows = []
        for name, n, f, route in PATTERNS:
            per = {l: st.mean(v) for l, v in bylib[name].items()}
            tot_l = sum(per.values()); top = max(per, key=per.get)
            lib_mean = tot_l / len(per); trim = (tot_l - per[top]) / len(per)
            nexec = sum(v > 0 for v in per.values()); topfrac = per[top] / tot_l if tot_l else 0.0
            rows.append((name, lib_mean, trim, nexec, top, topfrac, nexec >= 7 and topfrac <= 0.6, sites[name], route))
        with open(f"{ROOT}/learned/out/candidate_scan_train.tsv", "w") as f:
            f.write("pattern\tlib_dyn_pct\ttrim_dyn_pct\tlibs_executed\ttop_lib\ttop_lib_frac\trobust\tstatic_sites\troute\n")
            for r in rows:
                f.write(f"{r[0]}\t{r[1]:.3f}\t{r[2]:.3f}\t{r[3]}\t{r[4]}\t{r[5]:.2f}\t{int(r[6])}\t{r[7]}\t{r[8]}\n")
        print(f"{len(builds)} training builds in {len(libs)} libraries ({len(excl)} programs excluded)")
        print(f"{'pattern':44s} {'lib%':>6s} {'trim%':>6s} {'libs':>4s} {'top library':>16s} {'frac':>5s} {'rob':>3s} {'sites':>6s}")
        for r in sorted(rows, key=lambda r: -r[2]):
            print(f"{r[0]:44s} {r[1]:6.2f} {r[2]:6.2f} {r[3]:4d} {r[4]:>16s} {r[5]:5.2f} {int(r[6]):3d} {r[7]:6d}")
        return
    rows = []
    for name, n, f, route in PATTERNS:
        rows.append((name, st.mean(res[name]), 100 * saved_tot[name] / grand, hits[name], sites[name], route))
    suffix = "_" + os.path.basename(a.root.rstrip("/")) if a.root else ""
    with open(f"{ROOT}/learned/out/candidate_scan{suffix}.tsv", "w") as f:
        f.write("pattern\tmean_dyn_pct\tsuite_dyn_pct\tbuilds_executed\tstatic_sites\troute\n")
        for r in rows:
            f.write(f"{r[0]}\t{r[1]:.3f}\t{r[2]:.3f}\t{r[3]}\t{r[4]}\t{r[5]}\n")
    print(f"{len(builds)} held-out builds")
    print(f"{'pattern':44s} {'mean%':>6s} {'suite%':>6s} {'builds':>6s} {'sites':>6s}  route")
    for r in rows:
        print(f"{r[0]:44s} {r[1]:6.2f} {r[2]:6.2f} {r[3]:6d} {r[4]:6d}  {r[5]}")


if __name__ == "__main__":
    main()
