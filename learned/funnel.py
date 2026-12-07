"""The funnel: headroom -> found -> implementable, each measured on the held-out suite.

  headroom       bits the encoding spends per held-out instruction minus the context model's bound (F13)
  found          savings if every candidate pattern became an instruction: candidates are matched greedily
                 (longest first, non-overlapping) against each held-out build's blocks by CANONICAL KEY, with
                 immediates no wider than the candidate's recorded width; a match of n instructions and
                 b bytes saves b-4 bytes statically, (b-4) x count bytes dynamically, (n-1) x count instructions
  implementable  the same with only candidates the hardware filter passed (single_cycle; multi_cycle reported too)
  realised       measured on Ibex (week 7), not computed here

Savings are reported per build as % of that build's static bytes / dynamic bytes / dynamic instruction count,
averaged over the 42 held-out builds, and also on unshared (app-only) code for the static metric. Candidate
sets come from learned/out/candidates.tsv (every ranking, filtered to robust_dyn there) plus the top canonical
keys, capped at --top per source.

Output: learned/out/funnel.tsv and a summary print.
"""
import os, sys, argparse
from collections import defaultdict
import polars as pl
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "baselines"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "normalize"))
from canon import key_of
from abstract import Renamer, insn_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); BOUT = os.path.join(ROOT, "baselines", "out"); OUT = os.path.join(ROOT, "learned", "out")
CF_SYS = {"ecall", "ebreak", "mret", "sret", "uret", "wfi", "unimp", "dret", "fence", "fence.i", "sfence.vma"}

def candidate_sets(top):
    c = pl.read_csv(os.path.join(OUT, "candidates.tsv"), separator="\t")
    keys = pl.read_parquet(os.path.join(BOUT, "canon_keys.parquet")).drop_nulls("dfg_key")
    kmap = dict(zip(keys["pattern"], keys["dfg_key"])); wmap = dict(zip(keys["dfg_key"], keys["imm_width_max"]))
    def keyset(df): return {kmap[p]: wmap[kmap[p]] for p in df["pattern"] if p in kmap}
    sets = {"found (all candidates)": keyset(c), "implementable (single_cycle)": keyset(c.filter(pl.col("category") == "single_cycle")),
            "implementable+multi_cycle": keyset(c.filter(pl.col("category").is_in(["single_cycle", "multi_cycle"]))),
            "two_results (needs 2 write ports)": keyset(c.filter(pl.col("category") == "two_results"))}
    cl = os.path.join(OUT, "clusters.tsv")
    if os.path.exists(cl):   # encoder proposals: every key inside a novel cluster of the top 80 counts as found
        nv = pl.read_csv(cl, separator="\t").filter(pl.col("novel") & (pl.col("rank_dyn") <= 80))
        extra = {}
        for ks_ in nv["all_keys"]:
            for key_ in ks_.split("|"): extra.setdefault(key_, wmap.get(key_, 12))
        sets["found + encoder clusters"] = dict(sets["found (all candidates)"]); sets["found + encoder clusters"].update(extra)
    for k in (2, 3, 4):   # the canonical-key ranking's own top entries, in case a key had no surviving surface candidate
        cn = pl.read_csv(os.path.join(BOUT, f"canon_k{k}.tsv"), separator="\t").filter(pl.col("robust_dyn")).sort("dyn_trim", descending=True).head(top)
        for key_, w in zip(cn["dfg_key"], cn["imm_width_max"]):
            sets["found (all candidates)"].setdefault(key_, w)
            if "found + encoder clusters" in sets: sets["found + encoder clusters"].setdefault(key_, w)
    return sets

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--top", type=int, default=40); ap.add_argument("--per-key", action="store_true", help="also score each single_cycle / multi_cycle candidate alone")
    ap.add_argument("--without", default="", help="comma list of held-out programs to leave out of the scoring, e.g. nsichneu,statemate "
                    "(the two Embench programs that also exist in the training corpus by source, F10); writes funnel_without.tsv")
    a = ap.parse_args()
    sets = candidate_sets(a.top)
    if a.per_key:
        c = pl.read_csv(os.path.join(OUT, "candidates.tsv"), separator="\t").filter(pl.col("category").is_in(["single_cycle", "multi_cycle"]))
        keys = pl.read_parquet(os.path.join(BOUT, "canon_keys.parquet")).drop_nulls("dfg_key"); kmap = dict(zip(keys["pattern"], keys["dfg_key"])); wmap = dict(zip(keys["dfg_key"], keys["imm_width_max"]))
        for pat, cat in zip(c["pattern"], c["category"]):
            if pat in kmap: sets[f"[{cat}] {kmap[pat]}"] = {kmap[pat]: wmap[kmap[pat]]}
    ins = pl.read_parquet(os.path.join(NOUT, "instructions.parquet")).filter(~pl.col("is_data"))
    train_fps = set(ins.filter(pl.col("role") == "train")["fp"].drop_nulls().unique().to_list())
    ho = ins.filter(pl.col("role") == "heldout").sort(["lib", "prog", "opt", "block_id", "block_pos"])
    without = [x for x in a.without.split(",") if x]
    if without: ho = ho.filter(~pl.col("prog").is_in(without))
    results = {name: [] for name in sets}
    for key, g in ho.group_by(["lib", "prog", "opt"], maintain_order=True):
        ln_all = g["len"].to_list(); cnt_all = g["count_block"].to_list(); fps = g["fp"].to_list()
        tot = dict(static=float(sum(ln_all)), dyn_bytes=float(sum(l * c for l, c in zip(ln_all, cnt_all))), dyn_count=float(sum(cnt_all)), static_app=float(sum(l for l, f in zip(ln_all, fps) if f not in train_fps)))
        gains = {name: dict(static=0.0, dyn_bytes=0.0, dyn_count=0.0, static_app=0.0) for name in sets}
        for bkey, b in g.group_by("block_id", maintain_order=True):
            if b.height < 2: continue
            mn, fmt, rd, rs1, rs2, imm, uimm, bl, lo, cnt, fpb = (b[c].to_list() for c in ("mnemonic", "fmt", "rd", "rs1", "rs2", "imm", "uimm", "len", "lo_of_upper", "count_block", "fp"))
            n = len(mn)
            # texts of all windows once; keys computed lazily and cached
            cache = {}
            def wkey(i, j):
                if (i, j) not in cache:
                    rn = Renamer(); txt = " ; ".join(insn_text(mn[t], fmt[t], rd[t], rs1[t], rs2[t], imm[t], rn, uimm[t], lo[t]) for t in range(i, j + 1))
                    k_, widths = key_of(txt); cache[(i, j)] = (k_, max(widths) if widths else 0)
                return cache[(i, j)]
            for name, keys in sets.items():
                i = 0
                while i < n:
                    hit = None
                    for m in (4, 3, 2):
                        j = i + m - 1
                        if j >= n: continue
                        if any(fmt[t] in ("B", "J") or mn[t] == "jalr" or mn[t] in CF_SYS for t in range(i, j)): continue
                        k_, wmax = wkey(i, j)
                        if k_ is not None and k_ in keys and wmax <= keys[k_]: hit = (j, sum(bl[i:j + 1]), m); break
                    if hit:
                        j, nb, m = hit; c = float(cnt[i]); gg = gains[name]
                        gg["static"] += nb - 4; gg["dyn_bytes"] += (nb - 4) * c; gg["dyn_count"] += (m - 1) * c
                        if fpb[i] not in train_fps: gg["static_app"] += nb - 4
                        i = j + 1
                    else: i += 1
        for name in sets:
            results[name].append({m: 100.0 * gains[name][m] / tot[m] if tot[m] else 0.0 for m in tot})
    rows = []
    for name, per in results.items():
        mean = {m: sum(p[m] for p in per) / len(per) for m in per[0]}
        rows.append(dict(set=name, n_keys=len(sets[name]), static_pct=round(mean["static"], 2), static_app_pct=round(mean["static_app"], 2), dyn_bytes_pct=round(mean["dyn_bytes"], 2), dyn_count_pct=round(mean["dyn_count"], 2)))
    r = pl.DataFrame(rows); r.write_csv(os.path.join(OUT, "funnel_without.tsv" if without else "funnel.tsv"), separator="\t")
    print(f"held-out savings, mean over {len(next(iter(results.values())))} builds (% of static bytes / app-only static bytes / dynamic bytes / dynamic instruction count):")
    print(r.to_pandas().to_string(index=False))
    enc_s, enc_d, bound_s, bound_d = 22.74, 24.55, 13.14, 13.88
    print(f"\nheadroom (F13): static {enc_s - bound_s:.1f} of {enc_s} bits/instruction ({100*(enc_s-bound_s)/enc_s:.0f}%), dynamic {enc_d - bound_d:.1f} of {enc_d} ({100*(enc_d-bound_d)/enc_d:.0f}%)")
    print("note: static savings in % of bytes are directly comparable to the static headroom %; a saving of x% of bytes = x% of encoded bits.")

if __name__ == "__main__":
    main()
