#!/usr/bin/env python3
"""Per-site cycle accounting on Ibex (week 7): where does the cycle difference between two runs come from?

Takes two per-PC profiles of the timed region (ibex/profile_trace.py, collected by PROFILE=1
ibex/run-embench.sh) and the ELFs they ran, lines the two programs up instruction by instruction, and
splits the difference in cycles, exactly, into

  site      the instructions of a rewrite site (labelled __rvs_<pattern>_<n>_<file>_<seq> by peephole.py --mark)
            or, on the fusion route, of a pair the core fused, per family a1 / a2 / a4
  wake      the instruction that follows a site in address order. A retirement is charged the cycles since the
            previous one, so what a site does to the fetch buffer (F19: two 16-bit instructions become one
            32-bit word) shows up on its successor; site + wake is the site's own saving
  near      every other instruction of a function that executes a site
  far       functions that execute no site: pure code layout (alignment of branch targets to the 32-bit fetch
            port), the term F19's two-binary comparison could not separate
  unaligned instructions the line-up could not pair (reported; zero in a clean run)

The five add up to mcycle(reference) - mcycle(variant); the script asserts it.

Two modes, chosen by the arguments:
  rewrite   reference and variant are two binaries of the same compile, one with --keep and one rewritten
            (base-L<s> vs a1a2a4-L<s>, or zba-gcc-L<s> vs zba-a2a4-L<s>). Functions are matched in link order,
            instructions one to one, a site's n instructions against its one.
  fusion    one binary on two cores (x0 and x4). A site is a labelled site, or any other pair the core fused
            (family from the fused mnemonic: sh{k}add = a1, l*.idx = a2; `unlabelled`: libc, or a label between
            the two instructions, which the rewriter cannot take).

usage: site_profile.py REF_VARIANT REF_X VAR_VARIANT VAR_X [--out results/embench/sites_<name>.tsv]
  e.g. site_profile.py base-L0 0 a1a2a4-L0 3        (new-instruction route)
       site_profile.py base-L0 0 base-L0 4          (fusion route)
"""
import argparse
import bisect
import difflib
import glob
import os
import re
import subprocess
import sys
from collections import defaultdict

IBEX = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(IBEX)
BIN = f"{ROOT}/toolchain/rv32imc/bin/riscv32-unknown-elf-"
PAD = {"nop", "c.nop", "unimp", "c.unimp", ".word", ".2byte", ".4byte", ".short", ".insn", ".byte"}
SITE = re.compile(r"^__rvs_(a\d)_(\d)_(\d+)_(\d+)$")
CONTROL = {"j", "jal", "jalr", "jr", "ret", "call", "tail", "beqz", "bnez", "blez", "bgez", "bltz", "bgtz"}
FUSED = re.compile(r"^(sh[123]add|l(b|h|w|bu|hu)\.idx)")


def load_profile(path):
    """-> {pc: [retired, cycles, fused_retired]}, window cycles, window retirements."""
    prof = defaultdict(lambda: [0, 0, 0])
    with open(path) as f:
        head = dict(x.split("=") for x in f.readline()[2:].split())
        f.readline()
        for line in f:
            pc, insn, mn, n, c = line.rstrip("\n").split("\t")
            r = prof[int(pc, 16)]
            r[0] += int(n); r[1] += int(c)
            if FUSED.match(mn): r[2] += int(n)
    return prof, int(head["window_cycles"]), int(head["window_retired"])


class Elf:
    def __init__(self, path):
        self.path = path
        out = subprocess.run([BIN + "objdump", "-d", path], capture_output=True, text=True, check=True).stdout
        self.ins = []                       # (pc, size, mnemonic) in address order
        self.targets = set()                # addresses reached by a taken branch, a jump, or a return from a call
        for line in out.splitlines():
            m = re.match(r"\s*([0-9a-f]+):\s+([0-9a-f]+)\s+(\S+)", line)
            if not m: continue
            pc, size, mn = int(m.group(1), 16), len(m.group(2)) // 2, m.group(3)
            self.ins.append((pc, size, mn))
            if mn in CONTROL or mn.startswith("b"):
                t = re.search(r"\s([0-9a-f]+) <[^>]*>\s*$", line)
                if t: self.targets.add(int(t.group(1), 16))
                if mn in ("jal", "jalr", "call"): self.targets.add(pc + size)
        self.ins.sort()
        self.pcs = [i[0] for i in self.ins]
        funcs, self.sites = {}, {}          # sites: pc -> (pattern, n, "file_seq")
        out = subprocess.run([BIN + "readelf", "-sW", path], capture_output=True, text=True, check=True).stdout
        for line in out.splitlines():
            p = line.split()
            if len(p) < 8 or not p[0][:-1].isdigit() or p[6] in ("UND", "ABS"): continue
            addr, typ, name = int(p[1], 16) & ~1, p[3], p[7]
            m = SITE.match(name)
            if m: self.sites[addr] = (m.group(1), int(m.group(2)), f"{m.group(3)}_{m.group(4)}")
            elif typ == "FUNC": funcs.setdefault(addr, name)
        self.faddr = sorted(funcs); self.fname = [funcs[a] for a in self.faddr]

    def functions(self):
        """-> [(name, [index into self.ins ...])] in address order; code before the first function is '_pre'."""
        groups = defaultdict(list)
        for k, (pc, _, _) in enumerate(self.ins):
            groups[bisect.bisect_right(self.faddr, pc) - 1].append(k)
        return [(self.fname[f] if f >= 0 else "_pre", groups[f]) for f in sorted(groups)]


def tokens(E, idx, group):
    """A function as a list of (key, [pcs], site): one entry per instruction, one per rewrite site. In the
    reference (group) a site spans the n instructions it replaces, in the rewritten binary one."""
    out, i = [], 0
    while i < len(idx):
        pc = E.ins[idx[i]][0]; s = E.sites.get(pc)
        n = s[1] if s and group and i + s[1] <= len(idx) else 1
        out.append((("site", s[0], s[2]) if s else E.ins[idx[i]][2], [E.ins[k][0] for k in idx[i:i + n]], s))
        i += n
    return out


def units_rewrite(B, V):
    """Line the two binaries up. -> list of units (func, kind, family, [B pcs], [V pcs]) with kind 'site',
    'insn' or 'unaligned', and the number of functions that needed the slow path. The reference holds a site's n
    instructions where the variant holds one. The linker occasionally relaxes one binary differently (an
    address just inside or outside gp range costs an auipc), so a function whose instructions do not pair one to
    one is re-aligned by longest matching runs and only the odd instructions are left `unaligned`."""
    fb, fv = B.functions(), V.functions()
    units, slow = [], 0
    if [n for n, _ in fb] != [n for n, _ in fv]:
        sys.exit(f"function lists differ: {B.path} / {V.path}")
    for (name, ib), (_, iv) in zip(fb, fv):
        tb = tokens(B, ib, True); tv = tokens(V, iv, False)
        kb = [t[0] for t in tb]; kv = [t[0] for t in tv]
        def pair(x, y):
            if x[2] or y[2]:
                assert x[2] and y[2] and x[2][0] == y[2][0] and x[2][2] == y[2][2], f"{name}: site mismatch {x} {y}"
                return (name, "site", x[2][0], x[1], y[1])
            return (name, "insn", None, x[1], y[1])
        if len(tb) == len(tv) and all((x[2] is None) == (y[2] is None) for x, y in zip(tb, tv)):
            units += [pair(x, y) for x, y in zip(tb, tv)]
            continue
        slow += 1
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, kb, kv, autojunk=False).get_opcodes():
            if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1 and
                                 all((tb[i1 + k][2] is None) == (tv[j1 + k][2] is None) for k in range(i2 - i1))):
                units += [pair(tb[i1 + k], tv[j1 + k]) for k in range(i2 - i1)]
            else:
                units += [(name, "unaligned", None, t[1], []) for t in tb[i1:i2]]
                units += [(name, "unaligned", None, [], t[1]) for t in tv[j1:j2]]
    return units, slow


def units_fusion(B, pv):
    """One binary, two cores: units are the labelled sites, other fused pairs, and single instructions."""
    units = []
    for name, ib in B.functions():
        i = 0
        while i < len(ib):
            pc = B.ins[ib[i]][0]; s = B.sites.get(pc)
            if s and i + s[1] <= len(ib):
                units.append((name, "site", s[0], [B.ins[k][0] for k in ib[i:i + s[1]]], None)); i += s[1]
            elif pv.get(pc, (0, 0, 0))[2] and i + 1 < len(ib):
                units.append((name, "site", "unlabelled", [pc, B.ins[ib[i + 1]][0]], None)); i += 2
            else:
                units.append((name, "insn", None, [pc], None)); i += 1
    return units


def account(units, pb, pv, fusion, tb=frozenset(), tv=frozenset()):
    """-> per-family dict and the drift terms; every profile row must be consumed (checked by the caller).
    A site whose first instruction is a branch target (tb, tv: the two binaries' target sets) is also booked
    under *_bt: there the 32-bit fetch port can cost or save a cycle on arrival, depending on alignment, so
    its saving is not purely the instructions removed (week-7 review)."""
    fam = defaultdict(lambda: dict(static=0, executed_static=0, exec=0, fused=0, d_site=0, d_wake=0, d_ret=0,
                                   exec_bt=0, d_site_bt=0, d_ret_bt=0))
    # first pass: per-unit deltas and which functions execute a site
    rows = []; hot = set(); last_pc = last_func = None
    for func, kind, family, bp, vp in units:
        cb = sum(pb[p][1] for p in bp if p in pb); nb = sum(pb[p][0] for p in bp if p in pb)
        if fusion: vp = bp
        cv = sum(pv[p][1] for p in vp if p in pv); nv = sum(pv[p][0] for p in vp if p in pv)
        ex = pb[bp[0]][0] if bp and bp[0] in pb else 0
        fz = sum(pv[p][2] for p in vp if p in pv) if fusion else (ex if kind == "site" else 0)
        # reached other than by falling through: a static branch/jump/return target, or (from the profile, which
        # also sees indirect jumps) executed a different number of times than the instruction before it
        bt = kind == "site" and bool((bp and bp[0] in tb) or (vp and vp[0] in tv) or
                                     last_pc is None or last_func != func or pb.get(last_pc, (0,))[0] != ex)
        if bp: last_pc, last_func = bp[-1], func
        rows.append((func, kind, family, cb - cv, nb - nv, ex, fz, bt))
        if kind == "site" and ex: hot.add(func)
    drift = dict(near=0, far=0, unaligned=0)
    prev = None
    for func, kind, family, dc, dn, ex, fz, bt in rows:
        if kind == "site":
            f = fam[family]; f["static"] += 1; f["executed_static"] += ex > 0
            f["exec"] += ex; f["fused"] += fz; f["d_site"] += dc; f["d_ret"] += dn
            if bt: f["exec_bt"] += ex; f["d_site_bt"] += dc; f["d_ret_bt"] += dn
        elif kind == "unaligned": drift["unaligned"] += dc
        elif prev and prev[1] == "site" and prev[0] == func and prev[5]:
            fam[prev[2]]["d_wake"] += dc
        else: drift["near" if func in hot else "far"] += dc
        prev = (func, kind, family, dc, dn, ex)
    return fam, drift


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ref_variant"); ap.add_argument("ref_x"); ap.add_argument("var_variant"); ap.add_argument("var_x")
    ap.add_argument("--out")
    a = ap.parse_args()
    fusion = a.ref_variant == a.var_variant
    pdir = f"{IBEX}/build/profile"; edir = f"{IBEX}/build/embench"
    out = a.out or f"{IBEX}/results/embench/sites_{a.ref_variant}-x{a.ref_x}_{a.var_variant}-x{a.var_x}.tsv"
    lines = ["opt\tprog\tfamily\tstatic_sites\texecuted_static\texecutions\tfused\tcyc_site\tcyc_wake\tret_saved\t"
             "ref_cycles\tvar_cycles\tnear\tfar\tunaligned\tfuncs_realigned\texecutions_bt\tcyc_site_bt\tret_saved_bt"]
    tot = defaultdict(lambda: defaultdict(int)); builds = 0; pct = defaultdict(list)
    for pbf in sorted(glob.glob(f"{pdir}/{a.ref_variant}-x{a.ref_x}/*/*.tsv")):
        opt, prog = pbf.split("/")[-2], os.path.basename(pbf)[:-4]
        pvf = f"{pdir}/{a.var_variant}-x{a.var_x}/{opt}/{prog}.tsv"
        if not os.path.exists(pvf): continue
        pb, cb, rb = load_profile(pbf); pv, cv, rv = load_profile(pvf)
        B = Elf(f"{edir}/{a.ref_variant}/{opt}/{prog}.elf")
        V = None
        if fusion: units, bad = units_fusion(B, pv), 0
        else:
            V = Elf(f"{edir}/{a.var_variant}/{opt}/{prog}.elf"); units, bad = units_rewrite(B, V)
        # every executed PC must belong to exactly one unit, or the split would not add up
        seen_b = [p for u in units for p in u[3]]; seen_v = seen_b if fusion else [p for u in units for p in u[4]]
        assert len(set(seen_b)) == len(seen_b) and set(pb) <= set(seen_b), f"{opt}/{prog}: reference PCs outside the line-up"
        assert set(pv) <= set(seen_v), f"{opt}/{prog}: variant PCs outside the line-up"
        V = B if fusion else V
        fam, drift = account(units, pb, pv, fusion, B.targets, V.targets)
        total = sum(f["d_site"] + f["d_wake"] for f in fam.values()) + sum(drift.values())
        assert total == cb - cv, f"{opt}/{prog}: split {total} != cycle difference {cb - cv}"
        assert sum(f["d_ret"] for f in fam.values()) == rb - rv or drift["unaligned"], f"{opt}/{prog}: retirements"
        builds += 1
        for name in sorted(fam):
            f = fam[name]
            lines.append(f"{opt}\t{prog}\t{name}\t{f['static']}\t{f['executed_static']}\t{f['exec']}\t{f['fused']}\t"
                         f"{f['d_site']}\t{f['d_wake']}\t{f['d_ret']}\t{cb}\t{cv}\t{drift['near']}\t{drift['far']}\t"
                         f"{drift['unaligned']}\t{bad}\t{f['exec_bt']}\t{f['d_site_bt']}\t{f['d_ret_bt']}")
            for k in ("exec", "fused", "d_site", "d_wake", "d_ret", "exec_bt", "d_site_bt", "d_ret_bt"): tot[name][k] += f[k]
            pct[name].append(100 * (f["d_site"] + f["d_wake"]) / cb)
        if not fam:
            lines.append(f"{opt}\t{prog}\t-\t0\t0\t0\t0\t0\t0\t0\t{cb}\t{cv}\t{drift['near']}\t{drift['far']}\t{drift['unaligned']}\t{bad}\t0\t0\t0")
        for k in drift: tot["_drift"][k] += drift[k]; pct["_" + k].append(100 * drift[k] / cb)
        tot["_all"]["ref"] += cb; tot["_all"]["var"] += cv; tot["_all"]["bad"] += bad
        pct["_total"].append(100 * (cb - cv) / cb)
    with open(out, "w") as f: f.write("\n".join(lines) + "\n")
    n = builds; ref = tot["_all"]["ref"]
    print(f"{a.ref_variant} on x{a.ref_x}  ->  {a.var_variant} on x{a.var_x}   ({'fusion' if fusion else 'rewrite'} route, {n} builds)")
    print(f"total cycles saved: mean {sum(pct['_total']) / n:.3f}% of the reference, suite-wide {100 * (ref - tot['_all']['var']) / ref:.3f}%")
    print(f"{'family':11s} {'executions':>11s} {'fused':>10s} {'cov%':>6s} {'site':>10s} {'wake':>9s} {'cyc/site':>8s} {'mean%':>7s} {'suite%':>7s}")
    for name in sorted(k for k in tot if not k.startswith("_")):
        t = tot[name]; den = t["fused"] if fusion else t["exec"]
        print(f"{name:11s} {t['exec']:11d} {t['fused']:10d} {100 * t['fused'] / t['exec'] if t['exec'] else 0:6.1f} "
              f"{t['d_site']:10d} {t['d_wake']:9d} {(t['d_site'] + t['d_wake']) / den if den else 0:8.3f} "
              f"{sum(pct[name]) / n:7.3f} {100 * (t['d_site'] + t['d_wake']) / ref:7.3f}")
    print("cycles saved per instruction removed: sites that are not a branch target / sites that are (share of executions)")
    for name in sorted(k for k in tot if not k.startswith("_")):
        t = tot[name]; rn = t["d_ret"] - t["d_ret_bt"]
        print(f"{name:11s} {(t['d_site'] - t['d_site_bt']) / rn if rn else 0:8.4f} / {t['d_site_bt'] / t['d_ret_bt'] if t['d_ret_bt'] else 0:8.4f}"
              f"   ({100 * t['exec_bt'] / t['exec'] if t['exec'] else 0:.1f}% at a branch target)")
    d = tot["_drift"]
    for k in ("near", "far", "unaligned"):
        v = pct["_" + k]
        print(f"{'drift ' + k:28s} {d[k]:10d} cycles   mean {sum(v) / n:+.3f}%  range {min(v):+.3f} .. {max(v):+.3f}%")
    print(f"functions re-aligned (linker relaxation differs): {tot['_all']['bad']}   -> {os.path.relpath(out, ROOT)}")


if __name__ == "__main__":
    main()
