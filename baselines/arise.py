"""Week-3 baseline 4: an ARISE-style greedy generator and selector (Hager-Clukas, van Kempen,
Wallentowitz, arXiv:2508.07725), reimplemented from the paper's description.

The paper (6 pages, one listing, one algorithm box) leaves several choices unspecified. The ones made here
are stated so they can be cited as assumptions:
  A1 Candidates are contiguous runs of instructions inside a basic block (every example in the paper is;
     the matcher in Algorithm 1 slides over contiguous slices).
  A2 Only arithmetic/logic instructions take part ("ARISE is limited to arithmetic, and logical
     instructions"): R-type ALU/M ops and I-type ALU ops; no loads, stores, lui/auipc, or control flow.
  A3 "Data flow connection": each appended instruction reads the current candidate's output register.
  A4 MISO closing rule: the candidate closes when its intermediate output is "consumed elsewhere" (read
     by anything other than the next instruction, or live after the candidate). The paper also lists
     "overwriting an input operator", but its own Listing 1 (add t1,s0,a5 ; add a5,t1,a2) overwrites an
     input with the final result, so that rule is read as applying only to intermediates (a fused
     instruction reads all inputs before it writes). Listing 1 also shows an intermediate read later by
     an addi, contradicting the stated rule, so two variants are run: strict (intermediates must be dead)
     and permissive (no liveness requirement), to bracket what the paper did.
  A5 Encoding budget: 9-bit opcode, 5 bits per distinct register operand (inputs and the one output),
     plus the immediates' signed bit widths; total <= 32 bits (from the paper's xori_or_sltu example).
  A6 Generalisation: registers become roles; immediates are kept as widths. A narrower-width duplicate
     of a wider pattern is folded into the wider one ("replaceable ones are removed").
  A7 Selection (Algorithm 1): improvement = sum over non-overlapping matches of metric(slice) -
     metric(pattern), for three metrics: static bytes, dynamic bytes, dynamic instruction count; the top
     16 patterns per metric are selected (9-bit opcode => 16 instructions).
  A8 Pooling: the paper is ambiguous between per-program and suite-wide selection. We do both: in-sample
     per-program on the held-out suite (what ARISE reports: no held-out split) and suite-wide on the
     training corpus, then applied to the held-out programs (our protocol).
Evaluation follows the paper's Algorithm 1: the SELECTED patterns are rescanned over each program's blocks
with a greedy non-overlapping sequential match (longest pattern first), a slice matching a pattern's shape
with immediates no wider than the pattern's; the strict variant also requires the slice's intermediates to
be dead or overwritten in place. Matches are counted on the raw (non-deduplicated) binaries of each build,
and the three metrics are reported per build and as the arithmetic mean over the 42 held-out builds
(19 Embench-IoT + 2 CoreMark programs, x -Os/-O2), as the paper averages over programs. Like-for-like
columns: in-sample suite-wide (select on the held-out suite, rescan it) vs train-selected (select on the
training corpus, rescan the held-out suite). Static improvement is also reported on held-out code whose
function body does not occur in training (app-only), since 70% of held-out static bytes are shared libc.
Baseline here is GCC rv32imc -Os/-O2 (ARISE used LLVM/Seal5 -Oz with IMACFD), so absolute numbers are
not expected to match; the shape and the in-sample vs held-out gap are the point.

Outputs: baselines/out/arise_candidates_train.tsv, arise_results.tsv, and a summary print.
"""
import os, sys
from collections import defaultdict
import polars as pl
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "normalize"))
from abstract import Renamer, insn_text, reads_of, write_of, signed_bits, CALLER_SAVED_TEMPS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); OUT = os.path.join(ROOT, "baselines", "out"); os.makedirs(OUT, exist_ok=True)
ALU_R = {"add", "sub", "sll", "slt", "sltu", "xor", "srl", "sra", "or", "and", "mul", "mulh", "mulhsu", "mulhu", "div", "divu", "rem", "remu"}
ALU_I = {"addi", "slti", "sltiu", "xori", "ori", "andi", "slli", "srli", "srai"}
OPCODE_BITS = 9; N_SELECT = 16

def is_alu(mn, fmt): return (fmt == "R" and mn in ALU_R) or (fmt == "I" and mn in ALU_I)

def imm_width(mn, fmt, imm):
    if fmt != "I" or imm is None: return 0
    if mn in ("slli", "srli", "srai"): return 5
    return signed_bits(imm)

def encodable(regs, imm_bits):
    return OPCODE_BITS + 5 * len(regs) + imm_bits <= 32

STRICT = True

import re
IMM_TOKEN = re.compile(r",(-?\d+|b\d+|s|g|lo|u)$")
def text_of(mn, fmt, rd, rs1, rs2, imm, uimm, lo, i, j):
    rn = Renamer(); return " ; ".join(insn_text(mn[k], fmt[k], rd[k], rs1[k], rs2[k], imm[k], rn, uimm[k], lo[k]) for k in range(i, j + 1))
def shape_widths(mn, fmt, imm, text):
    """Shape = pattern with every immediate replaced by #; widths = signed bit widths of the immediates (0 if none)."""
    parts = text.split(" ; "); shape = " ; ".join(IMM_TOKEN.sub(",#", t) for t in parts)
    return shape, tuple(imm_width(m, f, v) for m, f, v in zip(mn, fmt, imm))

def generate_block(mn, fmt, rd, rs1, rs2, imm, uimm, ln, count, is_ret, lo):
    """Greedy, first-match, left to right. Returns candidates as (start, end_inclusive, pattern, bytes, n)."""
    n = len(mn); reads = [reads_of(fmt[k], rs1[k], rs2[k]) for k in range(n)]; writes = [write_of(fmt[k], rd[k]) for k in range(n)]
    def dead_after(r, pos):
        for k in range(pos + 1, n):
            if r in reads[k]: return False
            if writes[k] == r: return True
        return is_ret and r in CALLER_SAVED_TEMPS
    out = []; i = 0
    while i < n:
        if not is_alu(mn[i], fmt[i]) or writes[i] is None: i += 1; continue
        regs = set(reads[i]) | {writes[i]}; imm_bits = imm_width(mn[i], fmt[i], imm[i]); j = i; cur_out = writes[i]
        while j + 1 < n:
            k = j + 1
            if not is_alu(mn[k], fmt[k]) or writes[k] is None: break
            if cur_out not in reads[k]: break                                   # A3: must consume the current output
            # A4: the intermediate must be consumed only here: not read later in the block before it is rewritten
            # (strict variant); the permissive variant drops this check
            if STRICT and writes[k] != cur_out:      # k overwriting the intermediate makes it dead by construction
                later_read = any(cur_out in reads[m] for m in range(k + 1, n) if all(writes[q] != cur_out for q in range(k + 1, m)))
                if later_read or not dead_after(cur_out, k): break
            inputs = (regs - {cur_out}) | (set(reads[k]) - {cur_out})
            new_regs = inputs | {writes[k]}; new_bits = imm_bits + imm_width(mn[k], fmt[k], imm[k])
            if not encodable(new_regs, new_bits): break                           # A5: freely encodable bits exhausted
            regs = new_regs; imm_bits = new_bits; cur_out = writes[k]; j = k
        if j > i:
            out.append((i, j, text_of(mn, fmt, rd, rs1, rs2, imm, uimm, lo, i, j), sum(ln[i:j + 1]), j - i + 1))
        i = j + 1
    return out

def run(ins, role_filter, canonical_only, label):
    """Generate on the given rows; aggregate improvements per SHAPE (immediate widths folded to their maximum, A6)."""
    sub = ins.filter(role_filter & ~pl.col("is_data"))
    if canonical_only: sub = sub.filter(pl.col("canonical"))
    sub = sub.sort(["lib", "prog", "opt", "block_id", "block_pos"])
    agg = defaultdict(lambda: dict(static=0.0, dyn_bytes=0.0, dyn_count=0.0, occ=0, n=0, widths=None, example=None))
    for key, g in sub.group_by(["lib", "prog", "opt"], maintain_order=True):
        for bkey, b in g.group_by("block_id", maintain_order=True):
            if b.height < 2: continue
            mn, fmt, rd, rs1, rs2, imm, uimm, bl, lo = (b[c].to_list() for c in ("mnemonic", "fmt", "rd", "rs1", "rs2", "imm", "uimm", "len", "lo_of_upper"))
            is_ret = mn[-1] == "jalr" and rd[-1] == 0 and rs1[-1] == 1 and imm[-1] == 0
            cnt = (b["count_all"] if canonical_only else b["count_block"]).to_list(); ncl = b["n_copies"].to_list() if canonical_only else [1] * b.height
            for (i, j, pat, nbytes, nins) in generate_block(mn, fmt, rd, rs1, rs2, imm, uimm, bl, 0, is_ret, lo):
                shape, widths = shape_widths(mn[i:j + 1], fmt[i:j + 1], imm[i:j + 1], pat)
                c = float(cnt[i]); nc = int(ncl[i])
                a = agg[shape]; a["static"] += (nbytes - 4) * nc; a["dyn_bytes"] += (nbytes - 4) * c; a["dyn_count"] += (nins - 1) * c; a["occ"] += 1; a["n"] = nins
                a["widths"] = widths if a["widths"] is None else tuple(max(x, y) for x, y in zip(a["widths"], widths)); a["example"] = pat
    print(f"[{label}] {len(agg)} candidate shapes")
    return agg

def select(agg, metric): return [p for p, _ in sorted(agg.items(), key=lambda kv: kv[1][metric], reverse=True)[:N_SELECT]]

def rescan(ins, role_filter, selected, agg, train_fps=None):
    """Algorithm 1 over raw builds: greedy non-overlapping sequential matching of the selected shapes (longest
    first), immediates no wider than the shape's. Returns per-build totals and gains for the three metrics,
    plus static totals/gains restricted to functions whose fp is not in train_fps (app-only)."""
    sub = ins.filter(role_filter & ~pl.col("is_data")).sort(["lib", "prog", "opt", "block_id", "block_pos"])
    sel = sorted(((p, agg[p]["n"], agg[p]["widths"]) for p in selected), key=lambda x: -x[1])
    out = {}
    for key, g in sub.group_by(["lib", "prog", "opt"], maintain_order=True):
        ln_all = g["len"].to_list(); cnt_all = g["count_block"].to_list(); fps = g["fp"].to_list()
        unshared = [train_fps is not None and f not in train_fps for f in fps]
        t = dict(static=float(sum(ln_all)), dyn_bytes=float(sum(l * c for l, c in zip(ln_all, cnt_all))), dyn_count=float(sum(cnt_all)),
                 static_app=float(sum(l for l, u in zip(ln_all, unshared) if u)))
        gsum = dict(static=0.0, dyn_bytes=0.0, dyn_count=0.0, static_app=0.0)
        for bkey, b in g.group_by("block_id", maintain_order=True):
            if b.height < 2: continue
            mn, fmt, rd, rs1, rs2, imm, uimm, bl, lo, cnt, fpb = (b[c].to_list() for c in ("mnemonic", "fmt", "rd", "rs1", "rs2", "imm", "uimm", "len", "lo_of_upper", "count_block", "fp"))
            n = len(mn); reads = [reads_of(fmt[k], rs1[k], rs2[k]) for k in range(n)]; writes = [write_of(fmt[k], rd[k]) for k in range(n)]
            is_ret = mn[-1] == "jalr" and rd[-1] == 0 and rs1[-1] == 1 and imm[-1] == 0
            def dead_after(r, pos):
                for k in range(pos + 1, n):
                    if r in reads[k]: return False
                    if writes[k] == r: return True
                return is_ret and r in CALLER_SAVED_TEMPS
            i = 0
            while i < n:
                hit = None
                for shape, m, widths in sel:
                    j = i + m - 1
                    if j >= n or not all(is_alu(mn[k], fmt[k]) for k in range(i, j + 1)): continue
                    text = text_of(mn, fmt, rd, rs1, rs2, imm, uimm, lo, i, j)
                    sshape, swidths = shape_widths(mn[i:j + 1], fmt[i:j + 1], imm[i:j + 1], text)
                    if sshape != shape or any(a > b_ for a, b_ in zip(swidths, widths)): continue
                    if STRICT:   # every intermediate dead or overwritten by the next instruction in the slice
                        ok = True
                        for k in range(i, j):
                            r = writes[k]
                            if r is None: continue
                            later = any(r in reads[q] for q in range(k + 2, j + 1) if all(writes[x] != r for x in range(k + 1, q)))
                            if writes[k + 1] == r: continue
                            if later or not dead_after(r, k + 1) and all(writes[x] != r for x in range(k + 1, j + 1)): ok = False; break
                        if not ok: continue
                    hit = (j, sum(bl[i:j + 1]), m); break
                if hit:
                    j, nbytes, m = hit; c = float(cnt[i])
                    gsum["static"] += nbytes - 4; gsum["dyn_bytes"] += (nbytes - 4) * c; gsum["dyn_count"] += (m - 1) * c
                    if train_fps is not None and fpb[i] not in train_fps: gsum["static_app"] += nbytes - 4
                    i = j + 1
                else: i += 1
        out[key] = (t, gsum)
    return out

def pct(res, metric):
    vals = [100.0 * gsum[metric] / t[metric] if t[metric] else 0.0 for t, gsum in res.values()]
    return sum(vals) / len(vals) if vals else 0.0, vals

def main():
    global STRICT
    import argparse; ap = argparse.ArgumentParser(); ap.add_argument("--permissive", action="store_true"); a = ap.parse_args(); STRICT = not a.permissive
    tag = "permissive" if a.permissive else "strict"; print(f"variant: {tag}")
    ins = pl.read_parquet(os.path.join(NOUT, "instructions.parquet"))
    train = pl.col("role") == "train"; held = pl.col("role") == "heldout"
    train_fps = set(ins.filter(train)["fp"].drop_nulls().unique().to_list())
    agg_ho = run(ins, held, False, "held-out in-sample"); agg_tr = run(ins, train, True, "train")
    results = []
    for metric, name in (("static", "static_bytes"), ("dyn_bytes", "dynamic_bytes"), ("dyn_count", "dynamic_count")):
        sel_ho = select(agg_ho, metric); sel_tr = select(agg_tr, metric)
        r_in = rescan(ins, held, sel_ho, agg_ho, train_fps); r_out = rescan(ins, held, sel_tr, agg_tr, train_fps)
        m_in, _ = pct(r_in, metric); m_out, per = pct(r_out, metric)
        m_in_app, _ = pct(r_in, "static_app"); m_out_app, _ = pct(r_out, "static_app")
        results.append(dict(metric=name, insample_suitewide_pct=round(m_in, 2), train_selected_heldout_pct=round(m_out, 2),
                            insample_static_app_only_pct=round(m_in_app, 2) if metric == "static" else None, heldout_static_app_only_pct=round(m_out_app, 2) if metric == "static" else None,
                            overlap_16sets=len(set(sel_ho) & set(sel_tr))))
        print(f"\n== {name}: in-sample suite-wide {m_in:.2f}%  train-selected->held-out {m_out:.2f}%  (overlap of 16-sets: {len(set(sel_ho)&set(sel_tr))})" + (f"  | static on unshared (app-only) code: in-sample {m_in_app:.2f}%  held-out {m_out_app:.2f}%" if metric == "static" else ""))
        print("   train-selected top 16 (shape, max widths, example):")
        for p in sel_tr: print(f"     {agg_tr[p][metric]:14.0f}  n={agg_tr[p]['n']} occ={agg_tr[p]['occ']:6d} w={agg_tr[p]['widths']}  {agg_tr[p]['example']}")
        if metric == "dyn_count":
            keys = list(r_out.keys()); print("   per held-out build (train-selected):"); print("     " + ", ".join(f"{k[1]}/{k[2]}={v:.1f}" for k, v in sorted(zip(keys, per))))
    pl.DataFrame(results).write_csv(os.path.join(OUT, f"arise_results_{tag}.tsv"), separator="\t")
    pl.DataFrame([dict(shape=p, example=v["example"], n=v["n"], widths=str(v["widths"]), occ=v["occ"], static=v["static"], dyn_bytes=v["dyn_bytes"], dyn_count=v["dyn_count"]) for p, v in agg_tr.items()]).sort("dyn_count", descending=True).write_csv(os.path.join(OUT, f"arise_candidates_train_{tag}.tsv"), separator="\t")

if __name__ == "__main__":
    main()
