"""Week-3 baseline 3: dataflow-graph mining for dependent pairs the scheduler pulled apart.

An n-gram only sees adjacent instructions. Here, for every instruction j in a block and every register r
it reads, we find the producer i (last write of r before j in the block). If j - i >= 2 the pair is
NON-ADJACENT. It is a fusion candidate when the intermediate r is private to the pair: no instruction
between i and j reads r, and r is dead after j (rewritten later in the block before any read, or the block
ends in a return and r is a caller-saved temporary). We also check whether the two could be made adjacent
by moving j up to i+1 or i down to j-1 without changing results (no intervening instruction writes a
register the moved instruction reads, or reads/writes the register it writes; no memory operation is
reordered past another memory operation or a control transfer).

The pair's identity is its joint operand abstraction (same as the window patterns), so each non-adjacent
pair can be compared with the adjacent version of the same pattern from the n-gram table: the
non-adjacent share is exactly the weight an n-gram baseline cannot see.

Outputs: baselines/out/dfg_pairs.tsv and a summary print.
"""
import os, sys
from collections import defaultdict
import polars as pl
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "normalize"))
from abstract import Renamer, insn_text, reads_of, write_of, CALLER_SAVED_TEMPS, LOADS, STORES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); OUT = os.path.join(ROOT, "baselines", "out"); os.makedirs(OUT, exist_ok=True)
CF_SYS = {"ecall", "ebreak", "mret", "sret", "uret", "wfi", "unimp", "dret", "fence", "fence.i", "sfence.vma"}

def main():
    ins = pl.read_parquet(os.path.join(NOUT, "instructions.parquet")).filter(~pl.col("is_data") & (pl.col("role") == "train") & pl.col("canonical")) \
            .sort(["lib", "prog", "opt", "block_id", "block_pos"])
    cw = pl.read_parquet(os.path.join(NOUT, "copy_weights.parquet"))
    agg = defaultdict(lambda: dict(dyn_lib=0.0, dyn_raw=0.0, static_raw=0.0, static_lib=0.0, occ=0, gap_sum=0, movable=0, src=[]))
    n_pairs_total = 0; n_adj = 0; adj_fusable = [0.0]
    for key, g in ins.group_by(["lib", "prog", "opt", "block_id"], maintain_order=True):
        n = g.height
        if n < 3: continue
        mn, fmt, rd, rs1, rs2, imm, uimm, ln, lo = (g[c].to_list() for c in ("mnemonic", "fmt", "rd", "rs1", "rs2", "imm", "uimm", "len", "lo_of_upper"))
        wl_lib, wl_raw, wl_sl = g["lib_share"].to_list(), g["count_all"].to_list(), g["static_lib_w"].to_list()
        reads = [reads_of(fmt[k], rs1[k], rs2[k]) for k in range(n)]
        writes = [write_of(fmt[k], rd[k]) for k in range(n)]
        is_mem = [mn[k] in LOADS or mn[k] in STORES for k in range(n)]
        is_cf = [fmt[k] in ("B", "J") or mn[k] == "jalr" or mn[k] in CF_SYS for k in range(n)]
        is_ret = mn[-1] == "jalr" and rd[-1] == 0 and rs1[-1] == 1 and imm[-1] == 0
        ncop = int(g["n_copies"][0])
        fp = g["fp"][0]; fpos0 = g["func_pos"][0]
        last_write = {}
        for j in range(n):
            for r in set(reads[j]):
                i = last_write.get(r)
                if i is None: continue
                n_pairs_total += 1
                adjacent = j - i == 1
                if adjacent: n_adj += 1
                if is_cf[i]: continue
                between = range(i + 1, j)
                if any(r in reads[k] for k in between): continue          # intermediate read elsewhere: not private
                # dead after j? (j overwriting r itself makes the intermediate dead by construction)
                if writes[j] == r: dead = True
                else:
                    dead = None
                    for k in range(j + 1, n):
                        if r in reads[k]: dead = False; break
                        if writes[k] == r: dead = True; break
                    if dead is None: dead = is_ret and r in CALLER_SAVED_TEMPS
                if not dead: continue
                # An adjacent pair that passes the same private-and-dead test is the like-for-like denominator for
                # "how much of the fusable weight did the scheduler separate" (weeks 1-3 review; the first version
                # divided by all adjacent windows, dependent or not, and reported 12%).
                if adjacent: adj_fusable[0] += float(wl_lib[i]); continue
                # movable: j up to i+1, or i down to j-1
                def clash(moved, others):
                    wr = writes[moved]
                    for k in others:
                        if writes[k] is not None and writes[k] in reads[moved]: return True
                        if wr is not None and (wr in reads[k] or writes[k] == wr): return True
                        if is_mem[moved] and (is_mem[k] or is_cf[k]): return True
                    return False
                movable = (not clash(j, between)) or (not clash(i, between))
                rn = Renamer()
                pat = insn_text(mn[i], fmt[i], rd[i], rs1[i], rs2[i], imm[i], rn, uimm[i], lo[i]) + " ; " + insn_text(mn[j], fmt[j], rd[j], rs1[j], rs2[j], imm[j], rn, uimm[j], lo[j])
                a = agg[pat]
                a["dyn_lib"] += float(wl_lib[i]); a["dyn_raw"] += float(wl_raw[i]); a["static_raw"] += (ln[i] + ln[j]) * ncop; a["static_lib"] += (ln[i] + ln[j]) * float(wl_sl[i])
                a["occ"] += 1; a["gap_sum"] += j - i - 1; a["movable"] += movable
                if fpos0 is not None: a["src"].append((fp, int(fpos0) + i))
            if writes[j] is not None: last_write[writes[j]] = j
    print(f"dependent pairs: {n_pairs_total}, adjacent: {n_adj}, non-adjacent private+dead candidates: {sum(a['occ'] for a in agg.values())} in {len(agg)} patterns")
    rows = []
    for pat, a in agg.items():
        conc_lib, conc_frac, nlibs = None, None, 0
        if a["src"]:
            s = pl.DataFrame({"fp": [x for x, _ in a["src"]], "func_pos": [y for _, y in a["src"]]}).join(cw, on=["fp", "func_pos"], how="inner").group_by("src_lib").agg(pl.col("lib_share").sum().alias("w"))
            if s.height and s["w"].sum() > 0:
                s = s.sort("w", descending=True); conc_lib, conc_frac, nlibs = s["src_lib"][0], float(s["w"][0] / s["w"].sum()), s.height
        rows.append(dict(pattern=pat, dyn_lib_nonadj=a["dyn_lib"], dyn_raw_nonadj=a["dyn_raw"], static_raw_nonadj=a["static_raw"], static_lib_nonadj=a["static_lib"],
                         occ_nonadj=a["occ"], mean_gap=a["gap_sum"] / a["occ"], movable_frac=a["movable"] / a["occ"], n_libs=nlibs, top_lib=conc_lib, top_lib_frac=conc_frac))
    d = pl.DataFrame(rows)
    ng = pl.read_csv(os.path.join(OUT, "ngram_k2.tsv"), separator="\t").select("pattern", pl.col("dyn_lib").alias("dyn_lib_adj"), pl.col("dyn_raw").alias("dyn_raw_adj"), pl.col("static_lib").alias("static_lib_adj"), pl.col("rank_dyn_trim").alias("ngram_rank_trim"))
    d = d.join(ng, on="pattern", how="left").fill_null(0)
    d = d.with_columns((pl.col("dyn_lib_nonadj") + pl.col("dyn_lib_adj")).alias("dyn_lib_total"),
                       (pl.col("dyn_lib_nonadj") / (pl.col("dyn_lib_nonadj") + pl.col("dyn_lib_adj"))).alias("nonadj_frac"),
                       ((pl.col("n_libs") >= 7) & (pl.col("top_lib_frac") <= 0.6)).alias("robust"))
    d = d.with_columns(pl.col("dyn_lib_total").rank(descending=True).cast(pl.Int32).alias("rank_total")).sort("dyn_lib_nonadj", descending=True)
    d.write_csv(os.path.join(OUT, "dfg_pairs.tsv"), separator="\t")
    tot_adj = ng["dyn_lib_adj"].sum(); tot_non = d["dyn_lib_nonadj"].sum()
    print(f"\nper-library dynamic weight: adjacent dependent-or-not pairs (all k=2 windows) = {tot_adj:.4f}; non-adjacent private+dead dependent pairs = {tot_non:.4f} ({100*tot_non/(tot_adj+tot_non):.1f}% of the two)")
    print(f"fusable pairs (private, dead intermediate): adjacent = {adj_fusable[0]:.4f}, non-adjacent = {tot_non:.4f}; "
          f"{100 * tot_non / (adj_fusable[0] + tot_non):.1f}% of the fusable pair weight is non-adjacent")
    open(os.path.join(OUT, "dfg_summary.txt"), "w").write(
        f"fusable adjacent weight\t{adj_fusable[0]:.6f}\nfusable non-adjacent weight\t{tot_non:.6f}\n"
        f"non-adjacent share of fusable\t{tot_non / (adj_fusable[0] + tot_non):.4f}\nall adjacent k=2 windows\t{tot_adj:.6f}\n")
    print(f"movable (could be made adjacent): {d.select((pl.col('movable_frac')*pl.col('dyn_lib_nonadj')).sum())[0,0]/tot_non*100:.1f}% of non-adjacent weight")
    pd_opts = dict(index=False, max_colwidth=46)
    print("\n-- top 20 non-adjacent dependent pairs by per-library weight")
    print(d.head(20).select("pattern", pl.col("dyn_lib_nonadj").round(5), pl.col("dyn_lib_adj").round(5), pl.col("nonadj_frac").round(2), pl.col("mean_gap").round(1), pl.col("movable_frac").round(2), "n_libs", "top_lib", pl.col("top_lib_frac").round(2), "robust", "ngram_rank_trim").to_pandas().to_string(**pd_opts))
    print("\n-- patterns whose weight is MOSTLY non-adjacent (>60%) among the top 300 by total: what n-grams miss")
    print(d.filter((pl.col("rank_total") <= 300) & (pl.col("nonadj_frac") > 0.6) & pl.col("robust")).sort("dyn_lib_total", descending=True).head(15).select("pattern", pl.col("dyn_lib_total").round(5), pl.col("nonadj_frac").round(2), pl.col("mean_gap").round(1), pl.col("movable_frac").round(2), "n_libs", "rank_total").to_pandas().to_string(**pd_opts))
    print("\n-- top 15 by TOTAL (adjacent + non-adjacent), robust only: the n-gram ranking corrected for scheduling")
    print(d.filter(pl.col("robust")).sort("dyn_lib_total", descending=True).head(15).select("pattern", pl.col("dyn_lib_total").round(5), pl.col("nonadj_frac").round(2), "ngram_rank_trim", "rank_total").to_pandas().to_string(**pd_opts))

if __name__ == "__main__":
    main()
