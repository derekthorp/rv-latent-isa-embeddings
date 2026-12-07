#!/usr/bin/env python3
"""Upper bound on what a second register-file write port would buy on Ibex (2026-11-09, after week 6).

Question: the week-4 funnel (F15) rejected most frequent adjacent pairs for writing two registers. If Ibex had
a second write port, how many cycles could merging such pairs save on the held-out suite?

Model. For each of the 42 held-out baseline builds, the .text is disassembled (compressed forms expanded) and
joined with the Spike per-PC execution counts (corpus/counts). Basic blocks are cut at every branch or jump
target and after every control transfer. Inside a block, adjacent instructions (a, b) are merged greedily left
to right when the merged operation fits one issue slot of a small in-order core:
  - no multiply/divide, CSR or system instruction; b may be a branch or jump, a may not
  - at most one memory access
  - if b reads a's result, a must be an ALU operation (an ALU->ALU or ALU->address chain, as the built fusion;
    a load result consumed by b is a load-use and needs another cycle)
  - register reads from outside the pair <= R (Ibex: 2 read ports; R = 3 is reported as a further step)
  - ALU operations <= A. Ibex "small" has one ALU, which also forms load/store addresses and branch targets.
    A move (add rd,x0,rs / addi rd,rs,0), li and lui are wires (0); a load or store with offset 0 needs no
    address add (0); every other ALU op, address add, branch and jump is 1. Two ALU ops in series (b reads a's
    ALU result) need A = 2, except the built slli 1-3 -> add (a small pre-shifter in front of the adder).
    A = 1 isolates the second write port; A = 2 is a second ALU as well, i.e. pairwise dual issue.
  - writes: "1W" allows pairs leaving one register result (b overwrites what a wrote, or only one writes);
    "2W" also allows two distinct results
  - encoding: a 32-bit custom instruction with a 7-bit opcode and 3 form bits; every distinct register costs 5
    bits and the immediates (signed widths, branch offsets included) must fit what is left (22 - 5 x regs).
    "2W, any encoding" drops this rule (decoder fusion keeps the original instructions and needs no encoding).
Fetch: Ibex fetches 32 bits a cycle, so a pair of 32-bit instructions is present in one cycle only when the
prefetch buffer has run ahead; the *_f4 models merge only pairs of at most 4 bytes (two compressed
instructions), a lower bound on what the fetch port delivers (the built fusion caught 83% of its pairs).
Each merged pair saves exactly one cycle per execution. That is what the built decoder fusion measured on Ibex
(F19: 1.000 cycle per fused pair) and an optimistic assumption for loads and taken branches. Saving % of
dynamic instructions = pairs / Spike instructions. Cycles: pairs / (Spike instructions x CPI), with the CPI of
the same Embench build on Ibex (ibex/results/embench/base-x0.tsv, benchmark() region); CoreMark has instruction
% only. Calibration row: the families actually built (slli 1-3;add and add;lw/lbu 0, one result) through the
same model, against the 0.95% of cycles fusion measured on Ibex (base-x4).

Output: learned/out/two_port_bound.tsv (per build), learned/out/two_port_forms.tsv (top two-result forms) and a
printed summary.
"""
import csv
import glob
import os
import re
import statistics as st
import subprocess
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OBJDUMP = f"{ROOT}/toolchain/rv32imc/bin/riscv32-unknown-elf-objdump"
OUT = f"{ROOT}/learned/out"
ALU_R = {"add", "sub", "and", "or", "xor", "sll", "srl", "sra", "slt", "sltu"}
ALU_I = {"addi", "andi", "ori", "xori", "slli", "srli", "srai", "slti", "sltiu"}
LOADS = {"lb", "lh", "lw", "lbu", "lhu"}
STORES = {"sb", "sh", "sw"}
BRANCH = {"beq", "bne", "blt", "bge", "bltu", "bgeu"}
MULDIV = {"mul", "mulh", "mulhu", "mulhsu", "div", "divu", "rem", "remu"}
CF_TARGET = BRANCH | {"jal", "c.j", "c.jal", "c.beqz", "c.bnez"}
CF_ANY = CF_TARGET | {"jalr", "c.jr", "c.jalr", "ecall", "ebreak", "c.ebreak", "mret", "wfi"}


class I:
    __slots__ = ("pc", "size", "mn", "cls", "dst", "srcs", "imm", "target")


def mem(op):
    m = re.match(r"(-?\w+)\((x\d+)\)", op)
    return (int(m.group(1), 0), m.group(2)) if m else (None, None)


def num(s):
    try:
        return int(s, 0)
    except ValueError:
        return None


def parse(pc, size, mn, o):
    """Normalise one disassembled instruction into class, destination, sources, immediate."""
    x = I(); x.pc, x.size, x.dst, x.srcs, x.imm, x.target = pc, size, None, [], None, None
    # compressed -> base
    if mn == "c.slli": mn, o = "slli", [o[0], o[0], o[1]]
    elif mn in ("c.srli", "c.srai", "c.andi"): mn, o = mn[2:], [o[0], o[0], o[1]]
    elif mn in ("c.add", "c.sub", "c.and", "c.or", "c.xor"): mn, o = mn[2:], [o[0], o[0], o[1]]
    elif mn == "c.mv": mn, o = "add", [o[0], "x0", o[1]]
    elif mn == "c.li": mn, o = "addi", [o[0], "x0", o[1]]
    elif mn == "c.addi": mn, o = "addi", [o[0], o[0], o[1]]
    elif mn == "c.addi16sp": mn, o = "addi", ["x2", "x2", o[-1]]
    elif mn == "c.addi4spn": mn, o = "addi", [o[0], "x2", o[-1]]
    elif mn == "c.nop": mn, o = "addi", ["x0", "x0", "0"]
    elif mn in ("c.lw", "c.lwsp"): mn = "lw"
    elif mn in ("c.sw", "c.swsp"): mn = "sw"
    elif mn == "c.lui": mn = "lui"
    x.mn = mn
    tgt = lambda s: int(s.split()[0], 16)
    if mn in ALU_R: x.cls, x.dst, x.srcs = "alu", o[0], [o[1], o[2]]
    elif mn in ALU_I: x.cls, x.dst, x.srcs, x.imm = "alu", o[0], [o[1]], num(o[2])
    elif mn in ("lui", "auipc"): x.cls, x.dst, x.imm = "alu", o[0], num(o[1])
    elif mn in LOADS:
        off, base = mem(o[1]); x.cls, x.dst, x.srcs, x.imm = "load", o[0], [base], off
    elif mn in STORES:
        off, base = mem(o[1]); x.cls, x.srcs, x.imm = "store", [o[0], base], off
    elif mn in BRANCH: x.cls, x.srcs, x.target = "branch", [o[0], o[1]], tgt(o[2])
    elif mn in ("c.beqz", "c.bnez"): x.cls, x.srcs, x.target = "branch", [o[0]], tgt(o[1])
    elif mn == "jal": x.cls, x.dst, x.target = "jump", o[0], tgt(o[1])
    elif mn == "c.j": x.cls, x.target = "jump", tgt(o[0])
    elif mn == "c.jal": x.cls, x.dst, x.target = "jump", "x1", tgt(o[0])
    elif mn == "jalr":
        off, base = mem(o[1]) if len(o) > 1 else (None, None)
        x.cls, x.dst, x.srcs, x.imm = "jump", o[0], [base or o[-1]], off
    elif mn == "c.jr": x.cls, x.srcs = "jump", [o[0]]
    elif mn == "c.jalr": x.cls, x.dst, x.srcs = "jump", "x1", [o[0]]
    else: x.cls = "sys"   # mul/div, CSR, fence, ecall, unknown: never merged
    if x.dst == "x0": x.dst = None
    x.srcs = [s for s in x.srcs if s and s != "x0"]
    return x


def disasm(elf):
    out = subprocess.run([OBJDUMP, "-d", "-M", "no-aliases,numeric", elf], capture_output=True, text=True).stdout
    ins = []
    for line in out.splitlines():
        m = re.match(r"\s*([0-9a-f]+):\s+([0-9a-f]+)\s+(\S+)\s*(.*)", line)
        if not m: continue
        ops = m.group(4).split("#")[0].strip()
        o = [s.strip() for s in ops.split(",")] if ops else []
        try:
            ins.append(parse(int(m.group(1), 16), len(m.group(2)) // 2, m.group(3), o))
        except (IndexError, ValueError):
            x = I(); x.pc, x.size, x.mn, x.cls, x.dst, x.srcs, x.imm, x.target = \
                int(m.group(1), 16), len(m.group(2)) // 2, m.group(3), "sys", None, [], None, None
            ins.append(x)
    return ins


def leaders(ins):
    L = {x.target for x in ins if x.target is not None}
    for a, b in zip(ins, ins[1:]):
        if a.cls in ("branch", "jump", "sys") or b.pc != a.pc + a.size: L.add(b.pc)
    return L


def ibits(v):
    if v is None or v == 0: return 0
    return (v if v > 0 else ~v).bit_length() + 1


def alu_use(x):
    if x.cls == "alu":
        if x.mn in ("lui",) or (x.mn == "addi" and (x.imm == 0 or not x.srcs)) or (x.mn == "add" and len(x.srcs) == 1):
            return 0
        return 1
    if x.cls in ("load", "store"): return 0 if not x.imm else 1
    return 1   # branch, jump


def judge(a, b, R=2, encode=True, A=1):
    """None if the pair cannot be one slot, else (n_results, form string)."""
    if a.cls not in ("alu", "load", "store") or b.cls == "sys": return None
    ua, ub = alu_use(a), alu_use(b)
    pre_shift = a.mn == "slli" and a.imm in (1, 2, 3) and b.mn == "add"
    if ua + ub - (1 if pre_shift and a.dst in b.srcs else 0) > A: return None
    if a.cls in ("load", "store") and b.cls in ("load", "store"): return None
    if a.dst and a.dst in b.srcs and a.cls != "alu": return None          # load-use
    ext = set(a.srcs) | (set(b.srcs) - ({a.dst} if a.dst else set()))
    if len(ext) > R: return None
    writes = {w for w in (a.dst, b.dst) if w}
    if a.dst and b.dst == a.dst and a.dst not in b.srcs: return None      # a is dead: not a real pair
    nres = 1 if (len(writes) <= 1) else 2
    if encode:
        regs = set(a.srcs) | set(b.srcs) | writes
        imm = ibits(a.imm) + ibits(b.imm) + (13 if b.cls == "branch" else 0) + (21 if b.mn in ("jal", "c.j", "c.jal") else 0)
        if imm > 22 - 5 * len(regs): return None
    return nres, f"{a.mn};{b.mn}"


def built(a, b):
    """The families on Ibex: slli k(1-3);add and add;lw/lbu 0, one result (decoder fusion rule)."""
    if a.mn == "slli" and b.mn == "add" and a.imm in (1, 2, 3) and a.dst and b.dst == a.dst:
        return a.dst in b.srcs and len(set(b.srcs)) == 2
    if a.mn == "add" and b.mn in ("lw", "lbu") and b.imm == 0 and a.dst and b.dst == a.dst and b.srcs == [a.dst]:
        return len(a.srcs) == 2
    return False


def greedy(ins, cnt, L, ok):
    saved = 0; forms = Counter(); i = 0
    while i + 1 < len(ins):
        a, b = ins[i], ins[i + 1]
        r = ok(a, b) if b.pc not in L else None
        if r:
            e = min(cnt.get(a.pc, 0), cnt.get(b.pc, 0)); saved += e
            if isinstance(r, tuple) and r[0] == 2: forms[r[1]] += e
            i += 2
        else:
            i += 1
    return saved, forms


def counts(path):
    c = {}
    with open(path) as f:
        for line in f:
            p = line.split("\t"); c[int(p[0], 16)] = int(p[2])
    return c


one = lambda r: r if r and r[0] == 1 else None
MODELS = [   # name: W write ports, A ALUs, R read ports; anyenc = no encoding limit (decoder fusion)
    ("built", lambda a, b: built(a, b)),
    ("1W_1A", lambda a, b: one(judge(a, b))),
    ("2W_1A", lambda a, b: judge(a, b)),
    ("2W_1A_anyenc", lambda a, b: judge(a, b, encode=False)),
    ("1W_2A", lambda a, b: one(judge(a, b, A=2))),
    ("2W_2A", lambda a, b: judge(a, b, A=2)),
    ("2W_2A_3R_anyenc", lambda a, b: judge(a, b, A=2, R=3, encode=False)),
    ("built_f4", lambda a, b: a.size + b.size <= 4 and built(a, b)),
    ("1W_1A_f4", lambda a, b: a.size + b.size <= 4 and one(judge(a, b))),
    ("2W_1A_f4", lambda a, b: a.size + b.size <= 4 and judge(a, b)),
    ("2W_1A_anyenc_f4", lambda a, b: a.size + b.size <= 4 and judge(a, b, encode=False)),
]


def main():
    cpi = {}
    with open(f"{ROOT}/ibex/results/embench/base-x0.tsv") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            cpi[(r["opt"], r["prog"])] = int(r["mcycle"]) / int(r["minstret"])
    fus = {}
    with open(f"{ROOT}/ibex/results/embench/base-x4.tsv") as f4, open(f"{ROOT}/ibex/results/embench/base-x0.tsv") as f0:
        b0 = {(r["opt"], r["prog"]): int(r["mcycle"]) for r in csv.DictReader(f0, delimiter="\t")}
        for r in csv.DictReader(f4, delimiter="\t"):
            k = (r["opt"], r["prog"]); fus[k] = 100 * (b0[k] - int(r["mcycle"])) / b0[k]
    rows = []; forms_all = Counter()
    for lib in ("embench-iot", "coremark"):
        for elf in sorted(glob.glob(f"{ROOT}/corpus/build/{lib}/*/*.elf")):
            opt, prog = elf.split("/")[-2], os.path.basename(elf)[:-4]
            pcf = f"{ROOT}/corpus/counts/{lib}/{opt}/{prog}.pc.tsv"
            if not os.path.exists(pcf): continue
            ins = disasm(elf); cnt = counts(pcf); tot = sum(cnt.values()); L = leaders(ins)
            row = dict(lib=lib, opt=opt, prog=prog, instr=tot, cpi=cpi.get((opt, prog), float("nan")),
                       fusion_measured_cyc=fus.get((opt, prog), float("nan")))
            for name, ok in MODELS:
                s, forms = greedy(ins, cnt, L, ok)
                row[f"{name}_ins"] = 100 * s / tot
                row[f"{name}_cyc"] = 100 * s / (tot * row["cpi"]) if (opt, prog) in cpi else float("nan")
                if name == "2W_1A": forms_all.update({k: v / tot for k, v in forms.items()})
            rows.append(row)
    cols = list(rows[0])
    with open(f"{OUT}/two_port_bound.tsv", "w") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(f"{r[c]:.4f}" if isinstance(r[c], float) else str(r[c]) for c in cols) + "\n")
    with open(f"{OUT}/two_port_forms.tsv", "w") as f:
        f.write("form\tmean_dyn_pct_42\n")
        for k, v in forms_all.most_common(40):
            f.write(f"{k}\t{100 * v / len(rows):.4f}\n")
    emb = [r for r in rows if r["lib"] == "embench-iot"]
    m = lambda rs, c: st.mean(r[c] for r in rs)
    print(f"{len(rows)} held-out builds ({len(emb)} Embench with Ibex CPI)")
    print(f"{'model':16s} {'ins% (42)':>10s} {'cyc% Embench':>13s}")
    for name, _ in MODELS:
        print(f"{name:16s} {m(rows, name + '_ins'):10.2f} {m(emb, name + '_cyc'):13.2f}")
    meas = m(emb, "fusion_measured_cyc"); pred = m(emb, "built_cyc")
    print(f"calibration: built families, model {pred:.2f}% of Embench cycles vs fusion measured on Ibex {meas:.2f}% "
          f"(ratio {meas / pred:.2f})")
    for hi, lo, what in (("2W_1A", "1W_1A", "second write port alone"), ("2W_1A_anyenc", "1W_1A", "second write port, any encoding"),
                         ("2W_2A", "1W_2A", "second write port given a second ALU"),
                         ("2W_1A_f4", "1W_1A_f4", "second write port, 16-bit pairs only"),
                         ("2W_1A_anyenc_f4", "1W_1A_f4", "same, any encoding (fusion)")):
        inc = m(emb, hi + "_cyc") - m(emb, lo + "_cyc")
        print(f"{what:34s} ({hi} - {lo}): {inc:.2f}% Embench cycles, {m(rows, hi + '_ins') - m(rows, lo + '_ins'):.2f}% "
              f"instructions; x calibration {inc * meas / pred:.2f}% cycles")
    print(f"built families: pairs of <= 4 bytes are {100 * m(rows, 'built_f4_ins') / m(rows, 'built_ins'):.0f}% of the "
          f"model's pairs (fusion on Ibex caught 83.1% of executed sites)")
    print("top two-result forms under 2W_1A (mean % of dynamic instructions, 42 builds):")
    for k, v in forms_all.most_common(12):
        print(f"  {k:22s} {100 * v / len(rows):.3f}")


if __name__ == "__main__":
    main()
