"""Predicted saving of the frozen patterns on the baseline held-out binaries, at the rewriter's own level.

The week-4 funnel (learned/funnel.py) scores candidates by canonical key, where immediates are "#": its
shift-add key covers every shift amount and its add-then-load key every load offset, and it counts libc
code too. The rewriter accepts only k in {1,2,3} and offset 0 and only touches the program's own objects.
This script decodes each baseline ELF (rewrite/out/baseline, the Linux rebuild that reproduces the corpus
count tables), splits it into basic blocks exactly as normalize/blocks.py does (leaders: function entries,
direct branch/jump targets, edge-table targets, the instruction after a control transfer), and matches the
A1 / A2 patterns greedily left to right, non-overlapping, under three conditions:

  key      any shift amount, any offset that fits 12 bits        (what the funnel counted)
  pattern  k in {1,2,3}, offset 0                                 (what the rewriter does)
  app      pattern, restricted to functions from the program's own sources (what the rewriter can reach)

Per build: predicted dynamic instructions saved (sum of block counts over matched pairs, one per pair) as
a % of user instructions, predicted static bytes saved (pair bytes minus 4), sites per abstracted form.

usage: predict.py [--variant baseline]  -> rewrite/out/predict_<variant>.tsv
"""
import argparse, os, sys, struct, glob
from collections import Counter, defaultdict
import polars as pl
from elftools.elf.elffile import ELFFile
from elftools.elf.constants import SH_FLAGS
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "normalize"))
from decode import decode
from abstract import Renamer, insn_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBS = ("embench-iot", "coremark")
CF_SYS = {"ecall", "ebreak", "mret", "sret", "uret", "wfi", "unimp", "dret", "fence", "fence.i", "sfence.vma"}

def app_funcs(lib, prog, opt):
    """FUNC symbol names in the program's own objects (the null variant keeps them next to its ELF). A linked ELF
    cannot tell: its global symbols come after every local one, so STT_FILE attribution misfiles them."""
    names = set()
    for o in glob.glob(os.path.join(ROOT, "rewrite", "out", "null", "corpus", "build", lib, opt, prog + ".elf.s", "*.o")):
        with open(o, "rb") as fh:
            st = ELFFile(fh).get_section_by_name(".symtab")
            for s in st.iter_symbols():
                if s["st_info"]["type"] == "STT_FUNC" and s.name: names.add(s.name)
    return names

def load_elf(path):
    """(instructions sorted by pc, map FUNC addr -> name, sorted FUNC addrs)."""
    ins = []; func_file = {}; funcs = set()
    with open(path, "rb") as fh:
        elf = ELFFile(fh)
        symtab = elf.get_section_by_name(".symtab")
        for sym in symtab.iter_symbols():
            if sym["st_info"]["type"] == "STT_FUNC" and sym.name: func_file[sym["st_value"]] = sym.name; funcs.add(sym["st_value"])
        for sec in elf.iter_sections():
            if not (sec["sh_flags"] & SH_FLAGS.SHF_EXECINSTR) or sec["sh_type"] == "SHT_NOBITS": continue
            base = sec["sh_addr"]; data = sec.data(); n = len(data); pc = 0
            while pc + 2 <= n:
                half = struct.unpack_from("<H", data, pc)[0]
                if (half & 3) == 3 and pc + 4 <= n: word, ln = struct.unpack_from("<I", data, pc)[0], 4
                else: word, ln = half, 2
                i = None if half == 0 else decode(word, base + pc)
                ins.append((base + pc, ln, i)); pc += ln
    ins.sort(key=lambda t: t[0])
    return ins, func_file, sorted(funcs)

def blocks(ins, counts, edges_to, funcs):
    """Yield lists of (pc, len, Insn, count) per basic block."""
    leaders = set(funcs) | edges_to
    for pc, ln, i in ins:
        if i is not None and i.target() is not None: leaders.add(i.target())
    cur = []
    for pc, ln, i in ins:
        if i is None:
            if cur: yield cur; cur = []
            continue
        if pc in leaders and cur: yield cur; cur = []
        cur.append((pc, ln, i, counts.get(pc, 0)))
        if i.ends_block or i.mnemonic in CF_SYS: yield cur; cur = []
    if cur: yield cur

def match(i1, i2, level):
    """A1 / A2 under 'key' or 'pattern' conditions. Returns (pattern_id, abstracted form) or None."""
    if i1.mnemonic == "slli" and i2.mnemonic == "add" and i2.fmt == "R":
        X, A, k = i1.rd, i1.rs1, i1.imm; D = i2.rd
        if D != X or D == 0: return None
        if i2.rs1 == X and i2.rs2 != X: B = i2.rs2
        elif i2.rs2 == X and i2.rs1 != X: B = i2.rs1
        else: return None
        if level == "pattern" and k not in (1, 2, 3): return None
        if B == 0: return None
        rn = Renamer(); form = " ; ".join(insn_text(*t, rn) for t in ((i1.mnemonic, i1.fmt, i1.rd, i1.rs1, i1.rs2, i1.imm), (i2.mnemonic, i2.fmt, i2.rd, i2.rs1, i2.rs2, i2.imm)))
        return ("a1", form)
    if i1.mnemonic == "add" and i1.fmt == "R" and i2.mnemonic in ("lw", "lbu"):
        X, A, B = i1.rd, i1.rs1, i1.rs2; D = i2.rd
        if D != X or D == 0 or i2.rs1 != X or A == 0 or B == 0: return None
        if level == "pattern" and i2.imm != 0: return None
        rn = Renamer(); form = " ; ".join(insn_text(*t, rn) for t in ((i1.mnemonic, i1.fmt, i1.rd, i1.rs1, i1.rs2, i1.imm), (i2.mnemonic, i2.fmt, i2.rd, i2.rs1, i2.rs2, i2.imm)))
        return ("a2", form)
    return None

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--variant", default="baseline"); a = ap.parse_args()
    vroot = os.path.join(ROOT, "rewrite", "out", a.variant); rows = []; forms = defaultdict(Counter)
    for lib in LIBS:
        m = pl.read_csv(os.path.join(vroot, "corpus", "builds", f"{lib}.tsv"), separator="\t", infer_schema_length=0)
        for r in m.iter_rows(named=True):
            if r["spike_exit"] != "0": continue
            elf = os.path.join(vroot, r["elf"]); cp = os.path.join(vroot, r["counts"])
            counts = {}; edges_to = set()
            for line in open(cp + ".pc.tsv"): pc, ln, c = line.split("\t"); counts[int(pc, 16)] = int(c)
            for line in open(cp + ".edge.tsv"): f, t, c = line.split("\t"); edges_to.add(int(t, 16))
            ins, func_file, funcs = load_elf(elf)
            app = app_funcs(lib, r["prog"], r["opt"])
            if not app: print(f"warning: no null-variant objects for {lib}/{r['prog']}/{r['opt']}; app-only figures are 0", file=sys.stderr)
            # function of each pc -> app flag
            fa = sorted(func_file); import bisect
            def is_app(pc):
                j = bisect.bisect_right(fa, pc) - 1
                return j >= 0 and func_file[fa[j]] in app
            total_bytes = sum(ln for pc, ln, i in ins if i is not None); total_insns = int(r["user_insns"])
            app_bytes = sum(ln for pc, ln, i in ins if i is not None and is_app(pc))
            res = {lvl: dict(dyn=0, static=0, sites=0) for lvl in ("key", "pattern", "app")}
            for blk in blocks(ins, counts, edges_to, funcs):
                for lvl in ("key", "pattern", "app"):
                    i = 0
                    while i + 1 < len(blk):
                        pc1, l1, i1, c1 = blk[i]; pc2, l2, i2, c2 = blk[i + 1]
                        hit = match(i1, i2, "key" if lvl == "key" else "pattern")
                        if hit and (lvl != "app" or is_app(pc1)):
                            res[lvl]["dyn"] += c1; res[lvl]["static"] += l1 + l2 - 4; res[lvl]["sites"] += 1
                            forms[lvl][hit] += 1; i += 2
                        else: i += 1
            rows.append(dict(lib=lib, prog=r["prog"], opt=r["opt"], insns=total_insns, text_bytes=total_bytes, app_bytes=app_bytes,
                             **{f"{lvl}_{k}": v for lvl in res for k, v in res[lvl].items()},
                             **{f"{lvl}_dyn_pct": round(100.0 * res[lvl]["dyn"] / total_insns, 4) for lvl in res},
                             **{f"{lvl}_static_pct": round(100.0 * res[lvl]["static"] / total_bytes, 4) for lvl in res},
                             app_static_app_pct=round(100.0 * res["app"]["static"] / app_bytes, 4) if app_bytes else None))
    df = pl.DataFrame(rows); out = os.path.join(ROOT, "rewrite", "out", f"predict_{a.variant}.tsv"); df.write_csv(out, separator="\t")
    print(f"predicted savings on {df.height} baseline builds (mean of per-build %):")
    for lvl in ("key", "pattern", "app"):
        print(f"  {lvl:8s} dynamic {df[f'{lvl}_dyn_pct'].mean():.3f}%  static {df[f'{lvl}_static_pct'].mean():.3f}% of .text  sites {int(df[f'{lvl}_sites'].sum())}")
    print(f"  app      static {df['app_static_app_pct'].mean():.3f}% of app-only bytes")
    for lvl in ("key", "pattern", "app"):
        print(f"  forms ({lvl}):")
        for (p, f), c in sorted(forms[lvl].items(), key=lambda kv: -kv[1])[:12]: print(f"    {p}  {f:44s} {c:6d}")
    print(f"  table: {out}")

if __name__ == "__main__":
    main()
