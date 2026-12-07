"""Week-4 hardware filter: can a candidate become ONE instruction on a small in-order core (Ibex)?

Candidates come from every ranking (n-gram trim, byte-pair merges, dataflow-corrected pairs, canonical keys,
encoder clusters when present). Each is judged on the plan's constraints, using the windows table:
  src<=2        at most two register sources (Ibex register file: two read ports); n_ext_src
  one_result    at most one register result live after the window; fraction of occurrence weight where
                n_live_out <= 1 and every other intermediate is dead (liveness is context-dependent, so this
                is a fraction, not a boolean); passes if >= 0.9
  mem<=1        at most one memory access (one load-store unit)
  cf_last       control flow only in the last position (true by construction of windows)
  imm_fits      immediate bits fit the format: 2 sources -> <= 7 bits (funct7 reused), 1 source -> <= 12
                (I-type), 0 sources -> <= 20 (U-type); at most one wide immediate
  one_cycle     datapath depth: at most two dependent ALU operations, no multiply/divide chained with
                another op, a load may only be the LAST instruction (address from the fused ALU op, data
                consumed by nobody in the window); a load whose result is consumed inside the window needs
                the LSU writeback, flagged multi_cycle rather than rejected
Categories: single_cycle (all pass), multi_cycle (fails only one_cycle or mem<=1 with 2 memory ops of the
same kind from one base: a sequenced load/store pair, Zcmp-style), rejected.

Outputs: learned/out/candidates.tsv (every candidate, every rule, category, weights, sources) and a summary.
"""
import os, re, sys
from collections import defaultdict
import polars as pl
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "baselines"))
from canon import parse, imm_width, LOADS, STORES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); BOUT = os.path.join(ROOT, "baselines", "out"); OUT = os.path.join(ROOT, "learned", "out"); os.makedirs(OUT, exist_ok=True)
TOPN = 40
MULDIV = {"mul", "mulh", "mulhu", "mulhsu", "div", "divu", "rem", "remu"}
ALU = {"add", "sub", "and", "or", "xor", "sll", "srl", "sra", "slt", "sltu", "addi", "andi", "ori", "xori", "slli", "srli", "srai", "slti", "sltiu", "lui", "auipc", "mv"}

def datapath(pattern):
    """Return (depth, has_muldiv_chain, load_pos_ok, mem_ops, mem_kind_same_base)."""
    ins = [parse(t) for t in pattern.split(" ; ")]
    if any(i is None for i in ins): return None
    n = len(ins); depth = [1] * n; chain_mul = False; last_write = {}
    for k, i in enumerate(ins):
        producers = [last_write[s] for s in i.srcs if s in last_write]
        # A shift by 1..3 feeding an add is one pass through the adder with an operand pre-shift (Zba's sh{k}add,
        # and the address of a scaled indexed load), not two operations deep. The first version counted it as
        # two and rejected `slli ; add ; load` as too deep, although it is one cycle on Ibex (F23, F25).
        def dep(p):
            pre = i.mn == "add" and ins[p].mn == "slli" and str(ins[p].imm) in ("1", "2", "3")
            return depth[p] - (1 if pre else 0)
        d = 1 + max((dep(p) for p in producers), default=0); depth[k] = d
        if producers and (i.mn in MULDIV or any(ins[p].mn in MULDIV for p in producers)): chain_mul = True
        if i.dst and i.dst != "x0": last_write[i.dst] = k
    load_idx = [k for k, i in enumerate(ins) if i.form == "load"]
    load_consumed = any(any(ins[k].dst in j.srcs for j in ins[k + 1:]) for k in load_idx if ins[k].dst)
    mem = [i for i in ins if i.mem]
    same_base = len(mem) >= 2 and len({i.form for i in mem}) == 1 and len({i.srcs[0] for i in mem}) == 1
    return dict(depth=max(depth), muldiv_chain=chain_mul, load_consumed=load_consumed, n_mem=len(mem), mem_pair_same_base=same_base, n=n)

def imm_bits(pattern):
    ins = [parse(t) for t in pattern.split(" ; ")]
    ws = [imm_width(i.imm) for i in ins if i and i.imm is not None]
    # a branch or jump target is an immediate too (13 and 21 bits); the first version charged nothing for it,
    # the same omission F18 corrected in the dictionary (week-7 review)
    ws += [13 for i in ins if i and i.form == "branch"] + [21 for i in ins if i and i.form == "jal"]
    return sum(ws), sum(1 for x in ws if x > 5)

def main():
    w = pl.read_parquet(os.path.join(NOUT, "windows.parquet")).filter(pl.col("role") == "train")
    attrs = w.group_by("pattern_id").agg(pl.col("pattern").first(), pl.col("k").first(), pl.col("n_ext_src").first(), pl.col("n_written").first(), pl.col("n_mem").first(), pl.col("cf_last").first(),
                                         # one result: one register written at all, or one live after the window with
                                         # the intermediates dead. The first version had only the second test, whose
                                         # n_live_out also counts "the last instruction writes nothing" as a second
                                         # result, so `addi ; store` and `op ; branch` forms were misfiled (review).
                                         ((pl.col("n_written") <= 1) | ((pl.col("n_live_out") <= 1) & pl.col("intermediates_dead"))).cast(pl.Float64).mul(pl.col("lib_share")).sum().alias("w_one_result"), pl.col("lib_share").sum().alias("w_all"))
    attrs = attrs.with_columns((pl.col("w_one_result") / pl.col("w_all").clip(lower_bound=1e-12)).alias("one_result_frac"))
    # ---- gather candidates from every ranking
    cands = defaultdict(set)   # pattern -> set of sources
    for k in (2, 3, 4):
        ng = pl.read_csv(os.path.join(BOUT, f"ngram_k{k}.tsv"), separator="\t")
        for col in ("dyn_trim", "static_trim"):
            for p in ng.filter(pl.col("robust_dyn")).sort(col, descending=True).head(TOPN)["pattern"]: cands[p].add(f"ngram_{col}")
        cn = pl.read_csv(os.path.join(BOUT, f"canon_k{k}.tsv"), separator="\t").filter(pl.col("robust_dyn"))
        for col in ("dyn_trim", "static_trim"):
            for row in cn.sort(col, descending=True).head(TOPN).iter_rows(named=True):
                cands[row["top_members"].split(" | ")[0]].add(f"canon_{col}")
    for wgt in ("dyn_lib", "static_lib"):
        bp = pl.read_csv(os.path.join(BOUT, f"bpe_{wgt}.tsv"), separator="\t")
        for p in bp.head(TOPN)["pattern"]: cands[p].add(f"bpe_{wgt}")
    dfg = pl.read_csv(os.path.join(BOUT, "dfg_pairs.tsv"), separator="\t").filter(pl.col("robust")).sort("dyn_lib_total", descending=True).head(TOPN)
    for p in dfg["pattern"]: cands[p].add("dfg_total")
    cl = os.path.join(OUT, "clusters.tsv")
    if os.path.exists(cl):
        for p in pl.read_csv(cl, separator="\t").head(TOPN)["medoid"]: cands[p].add("encoder_cluster")
    print(f"{len(cands)} distinct candidate patterns from {len({s for v in cands.values() for s in v})} rankings")
    # ---- weights (per pattern) from the n-gram tables
    wt = pl.concat([pl.read_csv(os.path.join(BOUT, f"ngram_k{k}.tsv"), separator="\t").select("pattern", "dyn_trim", "dyn_raw", "static_trim", "n_libs_exec", "top_lib_frac", "heldout_dyn", "heldout_builds", "rank_dyn_trim", "rank_static_trim", "app_share", "n_libs_exec_app", "robust_app") for k in (2, 3, 4)])
    rows = []
    for p, srcs in cands.items():
        a = attrs.filter(pl.col("pattern") == p); dp = datapath(p)
        if a.height == 0 or dp is None: continue
        a = a.row(0, named=True); ib, nwide = imm_bits(p)
        nsrc = a["n_ext_src"]; budget = 7 if nsrc >= 2 else (12 if nsrc == 1 else 20)
        r = dict(pattern=p, k=a["k"], sources=",".join(sorted(srcs)), n_src=nsrc, n_mem=a["n_mem"], imm_bits=ib, depth=dp["depth"],
                 src_le2=nsrc <= 2, one_result=a["one_result_frac"] >= 0.9, one_result_frac=round(a["one_result_frac"], 2), mem_le1=a["n_mem"] <= 1, cf_last=True,   # windows end at control transfers by construction
                 imm_fits=(ib <= budget and nwide <= 1), one_cycle=(dp["depth"] <= 2 and not dp["muldiv_chain"] and not dp["load_consumed"]),
                 mem_pair_same_base=dp["mem_pair_same_base"], load_consumed=dp["load_consumed"], muldiv_chain=dp["muldiv_chain"])
        core = r["src_le2"] and r["one_result"] and r["imm_fits"]
        if core and r["mem_le1"] and r["one_cycle"]: cat = "single_cycle"
        elif core and ((not r["one_cycle"] and dp["load_consumed"] and r["mem_le1"]) or (not r["mem_le1"] and dp["mem_pair_same_base"])): cat = "multi_cycle"
        elif r["src_le2"] and r["imm_fits"] and not r["one_result"] and r["mem_le1"] and r["one_cycle"]: cat = "two_results"
        else: cat = "rejected"
        reasons = [n for n, ok in (("src>2", r["src_le2"]), ("results>1", r["one_result"]), ("mem>1", r["mem_le1"]), ("imm", r["imm_fits"]), ("depth/mul/ld-use", r["one_cycle"])) if not ok]
        r.update(category=cat, fail_reasons=";".join(reasons)); rows.append(r)
    c = pl.DataFrame(rows).join(wt, on="pattern", how="left").sort(["category", "dyn_trim"], descending=[False, True])
    c.write_csv(os.path.join(OUT, "candidates.tsv"), separator="\t")
    lines = [f"candidates: {c.height};  " + ", ".join(f"{k}={v}" for k, v in sorted(c.group_by('category').agg(pl.len()).iter_rows()))]
    for cat in ("single_cycle", "multi_cycle", "two_results"):
        sub = c.filter(pl.col("category") == cat).sort("dyn_trim", descending=True)
        lines.append(f"\n-- {cat}: top by dyn_trim"); lines.append(sub.head(15).select("pattern", pl.col("dyn_trim").round(5), pl.col("static_trim").round(4), "rank_dyn_trim", "n_src", "n_mem", "imm_bits", "depth", "one_result_frac", "heldout_builds", "sources").to_pandas().to_string(index=False, max_colwidth=58))
        lines.append(f"-- {cat}: top by static_trim"); lines.append(sub.sort("static_trim", descending=True).head(8).select("pattern", pl.col("static_trim").round(4), "rank_static_trim", "n_src", "imm_bits", "sources").to_pandas().to_string(index=False, max_colwidth=58))
    lines.append("\n-- rejected: why"); lines.append(c.filter(pl.col("category") == "rejected").group_by("fail_reasons").agg(pl.len(), pl.col("dyn_trim").sum().round(4)).sort("len", descending=True).to_pandas().to_string(index=False))
    txt = "\n".join(lines); print(txt); open(os.path.join(OUT, "hw_filter_summary.txt"), "w").write(txt)

if __name__ == "__main__":
    main()
