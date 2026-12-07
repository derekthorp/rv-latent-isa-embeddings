"""Unit test for rewrite/peephole.py on hand-written GCC-style assembly: every frozen form is rewritten, every
near miss is left alone, and transparent directives between the pair are kept. Run: .venv/bin/python rewrite/test_peephole.py"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from peephole import rewrite

def run(src, patterns=("a1", "a2")):
    out, stats = rewrite(src.split("\n"), list(patterns))
    return "\n".join(out), dict(stats)

def check(name, src, expect_out, expect_stats, patterns=("a1", "a2")):
    out, stats = run(src, patterns)
    ok = out == expect_out and stats == expect_stats
    print(("ok  " if ok else "FAIL") + " " + name)
    if not ok:
        print("--- got:\n" + out + "\n--- expected:\n" + expect_out + "\n--- stats got/expected:", stats, expect_stats)
    return ok

T = []
# A1 in place, k = 2, rs2 second
T.append(check("a1 in place", "\tslli\ta5,a5,2\n\tadd\ta5,a5,a4\n\tret", "\tsh2add\ta5,a5,a4\n\tret",
               {("a1", "slli r0,r0,2 ; add r0,r0,r1"): 1}))
# A1 in place, shifted register as the second add operand
T.append(check("a1 in place, swapped add", "\tslli\ta5,a5,1\n\tadd\ta5,a4,a5", "\tsh1add\ta5,a5,a4",
               {("a1", "slli r0,r0,1 ; add r0,r0,r1"): 1}))
# A1 fresh register
T.append(check("a1 fresh", "\tslli\ta5,a4,3\n\tadd\ta5,a5,a3", "\tsh3add\ta5,a4,a3",
               {("a1", "slli r1,r0,3 ; add r1,r1,r2"): 1}))
# A1 fresh with B = A  (slli r1,r0,2 ; add r1,r0,r1)
T.append(check("a1 fresh B=A", "\tslli\ta5,a4,2\n\tadd\ta5,a4,a5", "\tsh2add\ta5,a4,a4",
               {("a1", "slli r1,r0,2 ; add r1,r0,r1"): 1}))
# A1 near misses: k = 4; destination differs; add x,x,x; a label between; a branch between; .p2align between
for nm, src in [("k=4", "\tslli\ta5,a5,4\n\tadd\ta5,a5,a4"), ("dest differs", "\tslli\ta5,a4,2\n\tadd\ta3,a5,a2"),
                ("add x,x,x", "\tslli\ta5,a4,2\n\tadd\ta5,a5,a5"),
                ("branch", "\tslli\ta5,a5,2\n\tbeq\ta0,a1,.L4\n\tadd\ta5,a5,a4"), ("p2align", "\tslli\ta5,a5,2\n\t.p2align 2\n\tadd\ta5,a5,a4"),
                ("addi", "\tslli\ta5,a5,2\n\taddi\ta5,a5,4")]:
    T.append(check("a1 miss " + nm, src, src, {}))
T.append(check("a1 miss label (counted as blocked)", "\tslli\ta5,a5,2\n.L4:\n\tadd\ta5,a5,a4", "\tslli\ta5,a5,2\n.L4:\n\tadd\ta5,a5,a4",
               {("blocked_by_label_a1", "slli r0,r0,2 ; add r0,r0,r1"): 1}))
# A2: in place lw, fresh lbu, in place lbu, fresh lw (own label)
T.append(check("a2 lw in place", "\tadd\ta5,a5,a4\n\tlw\ta5,0(a5)", "\t.insn\tr 0x0b, 0x2, 0x0, a5, a5, a4\t# lw.idx a5,a5,a4",
               {("a2", "add r0,r0,r1 ; lw r0,0(r0)"): 1}))
T.append(check("a2 lbu fresh", "\tadd\ta5,a4,a3\n\tlbu\ta5,0(a5)", "\t.insn\tr 0x0b, 0x4, 0x0, a5, a4, a3\t# lbu.idx a5,a4,a3",
               {("a2", "add r2,r0,r1 ; lbu r2,0(r2)"): 1}))
T.append(check("a2 lbu in place (second operand)", "\tadd\ta5,a4,a5\n\tlbu\ta5,0(a5)", "\t.insn\tr 0x0b, 0x4, 0x0, a5, a4, a5\t# lbu.idx a5,a4,a5",
               {("a2", "add r1,r0,r1 ; lbu r1,0(r1)"): 1}))
T.append(check("a2 lw fresh (own label)", "\tadd\ta5,a4,a3\n\tlw\ta5,0(a5)", "\t.insn\tr 0x0b, 0x2, 0x0, a5, a4, a3\t# lw.idx a5,a4,a3",
               {("a2", "add r2,r0,r1 ; lw r2,0(r2)"): 1}))
# A2 near misses: nonzero offset; load into another register (intermediate live); lh; different base
for nm, src in [("offset", "\tadd\ta5,a5,a4\n\tlw\ta5,4(a5)"), ("live intermediate", "\tadd\ta5,a4,a3\n\tlbu\ta2,0(a5)"),
                ("lh", "\tadd\ta5,a5,a4\n\tlh\ta5,0(a5)"), ("other base", "\tadd\ta5,a5,a4\n\tlw\ta5,0(a4)"),
                ("%lo offset", "\tadd\ta5,a5,a4\n\tlw\ta5,%lo(sym)(a5)")]:
    T.append(check("a2 miss " + nm, src, src, {}))
# transparent directives between the pair are kept after the fused instruction; x-names normalised
T.append(check("loc between", "\tslli\tx15,x15,2\n\t.loc 1 12 3\n\t.cfi_offset 8, -4\n\tadd\tx15,x15,x14\n\tlw\ta0,0(sp)",
               "\tsh2add\ta5,a5,a4\n\t.loc 1 12 3\n\t.cfi_offset 8, -4\n\tlw\ta0,0(sp)", {("a1", "slli r0,r0,2 ; add r0,r0,r1"): 1}))   # x-names are emitted as ABI names
# the .attribute arch directive gains _zba only when a Zba mnemonic was emitted (gas ignores -march otherwise)
ATTR = '\t.attribute arch, "rv32i2p1_m2p0_c2p0_zmmul1p0_zca1p0"\n'
T.append(check("attribute arch gets zba", ATTR + "\tslli\ta5,a5,2\n\tadd\ta5,a5,a4", '\t.attribute arch, "rv32i2p1_m2p0_c2p0_zmmul1p0_zca1p0_zba"\n\tsh2add\ta5,a5,a4',
               {("a1", "slli r0,r0,2 ; add r0,r0,r1"): 1}))
T.append(check("attribute arch untouched without a1 sites", ATTR + "\tadd\ta5,a5,a4\n\tlw\ta5,0(a5)", ATTR + "\t.insn\tr 0x0b, 0x2, 0x0, a5, a5, a4\t# lw.idx a5,a5,a4",
               {("a2", "add r0,r0,r1 ; lw r0,0(r0)"): 1}))
# -g debug labels between the pair are transparent (never branch targets); a .L<digits> label is not
T.append(check("LVL label between", "\tslli\ta5,a5,2\n.LVL7:\n\tadd\ta5,a5,a4", "\tsh2add\ta5,a5,a4\n.LVL7:", {("a1", "slli r0,r0,2 ; add r0,r0,r1"): 1}))
T.append(check("LBB/LBE labels between", "\tadd\ta5,a4,a3\n.LBE12:\n.LBB13:\n\t.loc 1 9 5\n\tlbu\ta5,0(a5)",
               "\t.insn\tr 0x0b, 0x4, 0x0, a5, a4, a3\t# lbu.idx a5,a4,a3\n.LBE12:\n.LBB13:\n\t.loc 1 9 5", {("a2", "add r2,r0,r1 ; lbu r2,0(r2)"): 1}))
T.append(check("LM and LCFI labels between", "\tslli\ta5,a5,2\n.LVL19:\n.LM80:\n.LCFI3:\n\tadd\ta5,s0,a5", "\tsh2add\ta5,a5,s0\n.LVL19:\n.LM80:\n.LCFI3:", {("a1", "slli r0,r0,2 ; add r0,r0,r1"): 1}))
T.append(check("LVL-like but numeric .L label is a block end (counted as blocked)", "\tslli\ta5,a5,2\n.L7:\n\tadd\ta5,a5,a4", "\tslli\ta5,a5,2\n.L7:\n\tadd\ta5,a5,a4",
               {("blocked_by_label_a1", "slli r0,r0,2 ; add r0,r0,r1"): 1}))
T.append(check("function label is a block end", "\tslli\ta5,a5,2\nfoo:\n\tadd\ta5,a5,a4", "\tslli\ta5,a5,2\nfoo:\n\tadd\ta5,a5,a4", {("blocked_by_label_a1", "slli r0,r0,2 ; add r0,r0,r1"): 1}))
T.append(check("numeric local label is a block end", "\tslli\ta5,a5,2\n1:\n\tadd\ta5,a5,a4", "\tslli\ta5,a5,2\n1:\n\tadd\ta5,a5,a4", {("blocked_by_label_a1", "slli r0,r0,2 ; add r0,r0,r1"): 1}))
# greedy non-overlapping, left to right: slli;add;lw -> sh2add ; lw (the add is consumed by a1)
T.append(check("chain slli;add;lw", "\tslli\ta5,a5,2\n\tadd\ta5,a5,a4\n\tlw\ta5,0(a5)", "\tsh2add\ta5,a5,a4\n\tlw\ta5,0(a5)",
               {("a1", "slli r0,r0,2 ; add r0,r0,r1"): 1}))
T.append(check("chain with a2 only", "\tslli\ta5,a5,2\n\tadd\ta5,a5,a4\n\tlw\ta5,0(a5)", "\tslli\ta5,a5,2\n\t.insn\tr 0x0b, 0x2, 0x0, a5, a5, a4\t# lw.idx a5,a5,a4",
               {("a2", "add r0,r0,r1 ; lw r0,0(r0)"): 1}, patterns=("a2",)))
# A4 scaled indexed loads (after week 6): the chain, the Zba pair, the other widths unscaled; a4 wins over a1/a2
A4 = ("a1", "a2", "a4")
T.append(check("a4 chain lw", "\tslli\ta5,a5,2\n\tadd\ta5,a5,a4\n\tlw\ta5,0(a5)", "\t.insn\tr 0x0b, 0x2, 0x4, a5, a5, a4\t# lw.idx.s2 a5,a5,a4",
               {("a4", "slli r0,r0,2 ; add r0,r0,r1 ; lw r0,0(r0)"): 1}, patterns=A4))
T.append(check("a4 chain fresh, swapped add, lbu", "\tslli\ta5,a1,1\n\tadd\ta5,a0,a5\n\tlbu\ta5,0(a5)", "\t.insn\tr 0x0b, 0x4, 0x2, a5, a1, a0\t# lbu.idx.s1 a5,a1,a0",
               {("a4", "slli r1,r0,1 ; add r1,r1,r2 ; lbu r1,0(r1)"): 1}, patterns=A4))
T.append(check("a4 chain with .loc lines kept", "\tslli\ta5,a5,3\n\t.loc 1 2 3\n\tadd\ta5,a5,a4\n.LVL3:\n\tlhu\ta5,0(a5)",
               "\t.insn\tr 0x0b, 0x5, 0x6, a5, a5, a4\t# lhu.idx.s3 a5,a5,a4\n\t.loc 1 2 3\n.LVL3:",
               {("a4", "slli r0,r0,3 ; add r0,r0,r1 ; lhu r0,0(r0)"): 1}, patterns=A4))
T.append(check("a4 zba pair", "\tsh2add\ta5,a1,a0\n\tlw\ta5,0(a5)", "\t.insn\tr 0x0b, 0x2, 0x4, a5, a1, a0\t# lw.idx.s2 a5,a1,a0",
               {("a4", "sh2add r2,r0,r1 ; lw r2,0(r2)"): 1}, patterns=("a2", "a4")))
T.append(check("a4 unscaled lh", "\tadd\ta5,a5,a4\n\tlh\ta5,0(a5)", "\t.insn\tr 0x0b, 0x1, 0x0, a5, a5, a4\t# lh.idx a5,a5,a4",
               {("a4", "add r0,r0,r1 ; lh r0,0(r0)"): 1}, patterns=A4))
T.append(check("a4 leaves unscaled lw to a2", "\tadd\ta5,a5,a4\n\tlw\ta5,0(a5)", "\t.insn\tr 0x0b, 0x2, 0x0, a5, a5, a4\t# lw.idx a5,a5,a4",
               {("a2", "add r0,r0,r1 ; lw r0,0(r0)"): 1}, patterns=A4))
def miss(nm, src, pats=("a4",)):
    out, stats = run(src, pats); ok = out == src and not any(k[0] == "a4" for k in stats)
    print(("ok  " if ok else "FAIL") + " a4 miss " + nm); return ok
T.append(miss("offset", "\tslli\ta5,a5,2\n\tadd\ta5,a5,a4\n\tlw\ta5,4(a5)"))
T.append(miss("live intermediate", "\tsh2add\ta5,a1,a0\n\tlw\ta3,0(a5)"))
T.append(miss("k=4 chain", "\tslli\ta5,a5,4\n\tadd\ta5,a5,a4\n\tlw\ta5,0(a5)"))
T.append(miss("label before load", "\tsh2add\ta5,a1,a0\n.L3:\n\tlw\ta5,0(a5)"))
T.append(miss("store", "\tsh2add\ta5,a1,a0\n\tsw\ta2,0(a5)"))
T.append(miss("add x,x,x chain", "\tslli\ta5,a4,2\n\tadd\ta5,a5,a5\n\tlw\ta5,0(a5)"))
T.append(check("none", "\tslli\ta5,a5,2\n\tadd\ta5,a5,a4", "\tslli\ta5,a5,2\n\tadd\ta5,a5,a4", {}, patterns=()))
print(f"{sum(T)} / {len(T)} passed"); sys.exit(0 if all(T) else 1)
