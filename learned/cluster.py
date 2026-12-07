"""Week-4 quantisation: clusters of the encoder embedding -> candidate instruction definitions.

Input: learned/out/encoder_patterns.parquet (one row per training pattern: embedding, canonical key, family
key, weights). Only the patterns that carry --cover (default 95%) of the per-library weight are clustered,
at a resolution of one cluster per two canonical keys among them (capped at 6000), so a cluster typically
merges a couple of keys rather than dozens (spherical k-means on the unit vectors, unweighted).
A cluster is `novel` when it spans >= 2 keys, no key holds >= 80% of its weight, AND >= 80% of its weight
shares one FAMILY key (same computation, opcodes or widths varying): that is an actionable proposal for an
instruction with an opcode or width field. Clusters mixing families are reported but not proposed.
Each cluster is summarised by its medoid (the member closest to the centroid), its members and the canonical
keys they span, the weights it accumulates, and what VARIES across members: immediate classes, opcodes,
destination placement. A cluster that spans several canonical keys is a grouping the exact layer could not
make; those are the encoder's proposals and are flagged `novel`. Their value is compared with the best
single key inside them (rank gain), under per-library weight.

Outputs: learned/out/clusters.tsv, cluster_summary.txt.
"""
import os, re, argparse
from collections import Counter, defaultdict
import numpy as np, polars as pl
from sklearn.cluster import MiniBatchKMeans

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "learned", "out"); BOUT = os.path.join(ROOT, "baselines", "out")
MN = re.compile(r"(^|; )(\S+) ")

def variation(patterns):
    mn_seqs = {tuple(re.findall(r"(?:^|; )(\S+) ", p)) for p in patterns}
    shapes = {re.sub(r",(-?\d+|b\d+|s|g|lo|u)(?=[,)]|$)", ",#", p) for p in patterns}
    dests = {tuple(tuple(re.findall(r"^(?:\S+) (r\d+|x0|ra|sp|gp|tp)", t)) for t in p.split(" ; ")) for p in patterns}
    return dict(opcodes_vary=len(mn_seqs) > 1, imm_vary=len(shapes) < len(set(patterns)), dest_vary=len(dests) > 1, n_opcode_seqs=len(mn_seqs))

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--k", type=int, default=0, help="clusters; 0 = half the number of keys in the covered subset"); ap.add_argument("--cover", type=float, default=0.95)
    ap.add_argument("--input", default="encoder_patterns.parquet"); ap.add_argument("--seed", type=int, default=0); a = ap.parse_args()
    d = pl.read_parquet(os.path.join(OUT, a.input))
    wsum = d["dyn_lib"].to_numpy() + d["static_lib"].to_numpy()
    order = np.argsort(-wsum); cum = np.cumsum(wsum[order]) / wsum.sum(); keep = order[: int(np.searchsorted(cum, a.cover)) + 1]
    d = d[keep.tolist()]
    Z = np.array(d["emb"].to_list(), dtype=np.float32); Z /= np.linalg.norm(Z, axis=1, keepdims=True) + 1e-9
    wts = np.sqrt(d["dyn_lib"].to_numpy() + d["static_lib"].to_numpy() + 1e-12)
    nkeys = d["dfg_key"].n_unique(); k = a.k or min(6000, max(50, nkeys // 2))   # capped: MiniBatchKMeans cost grows with k
    print(f"clustering {d.height} patterns covering {a.cover:.0%} of weight ({nkeys} keys) into {k} clusters", flush=True)
    # unweighted fit: the covered subset already selects by weight, and per-point weights spanning many orders of
    # magnitude collapse MiniBatchKMeans onto a handful of centroids
    km = MiniBatchKMeans(n_clusters=k, random_state=a.seed, batch_size=8192, n_init=3, reassignment_ratio=0.05).fit(Z)
    lab = km.labels_; cent = km.cluster_centers_
    key_rank = {}
    for kk in (2, 3, 4):
        cn = pl.read_csv(os.path.join(BOUT, f"canon_k{kk}.tsv"), separator="\t")
        key_rank.update(dict(zip(cn["dfg_key"], cn["rank_dyn_trim"])))
    pats = d["pattern"].to_list(); keys = d["dfg_key"].to_list(); fams = d["fam_key"].to_list(); dyn = d["dyn_lib"].to_numpy(); sta = d["static_lib"].to_numpy(); ks = d["k"].to_list()
    rows = []
    for c in range(k):
        idx = np.flatnonzero(lab == c)
        if len(idx) == 0: continue
        sims = Z[idx] @ cent[c] / (np.linalg.norm(cent[c]) + 1e-9); med = idx[int(np.argmax(sims))]
        kc = Counter(); kw = defaultdict(float); fw = defaultdict(float); tw = float((dyn[idx] + sta[idx]).sum()) + 1e-12
        for i in idx: kc[keys[i]] += 1; kw[keys[i]] += dyn[i] + sta[i]; fw[fams[i]] += dyn[i] + sta[i]
        top_keys = sorted(kw.items(), key=lambda kv: -kv[1])[:3]; top_fam = max(fw.items(), key=lambda kv: kv[1])
        v = variation([pats[i] for i in idx])
        rows.append(dict(cluster=c, medoid=pats[med], k=ks[med], n_members=len(idx), n_keys=len(kc), n_fams=len(fw),
                         dyn_lib=float(dyn[idx].sum()), static_lib=float(sta[idx].sum()), top_key_frac=top_keys[0][1] / tw, fam_frac=top_fam[1] / tw, fam_key=top_fam[0],
                         best_key_rank=min(key_rank.get(k_, 10**6) for k_ in kc), top_keys=" | ".join(k_ for k_, _ in top_keys), all_keys="|".join(kc), mean_sim=float(sims.mean()), **v))
    t = pl.DataFrame(rows).with_columns(pl.col("dyn_lib").rank(descending=True).cast(pl.Int32).alias("rank_dyn"), pl.col("static_lib").rank(descending=True).cast(pl.Int32).alias("rank_static"))
    t = t.with_columns(((pl.col("n_keys") >= 2) & (pl.col("top_key_frac") < 0.8) & (pl.col("fam_frac") >= 0.8)).alias("novel"),
                       ((pl.col("n_keys") >= 2) & (pl.col("fam_frac") < 0.8)).alias("mixed")).sort("dyn_lib", descending=True)
    t.write_csv(os.path.join(OUT, "clusters.tsv"), separator="\t")
    lines = [f"clusters: {t.height}; novel (>=2 keys, dominant key < 80%, one family >= 80%): {int(t['novel'].sum())}; mixed-family: {int(t['mixed'].sum())}; single-key: {int((t['n_keys'] == 1).sum())}; mean within-cluster cosine {t['mean_sim'].mean():.3f}",
             "\n-- top 20 clusters by per-library dynamic weight"]
    lines.append(t.head(20).select("medoid", pl.col("dyn_lib").round(5), "n_members", "n_keys", pl.col("top_key_frac").round(2), pl.col("fam_frac").round(2), "best_key_rank", "rank_dyn", "novel", "mixed", "opcodes_vary", "imm_vary", "dest_vary").to_pandas().to_string(index=False, max_colwidth=56))
    lines.append("\n-- novel clusters in the top 80 (same computation family, opcodes/widths vary: proposals for an instruction with a field)")
    nv = t.filter(pl.col("novel") & (pl.col("rank_dyn") <= 80))
    lines.append(nv.select("medoid", "rank_dyn", "best_key_rank", "n_keys", pl.col("top_key_frac").round(2), "opcodes_vary", "imm_vary", "dest_vary", "fam_key").to_pandas().to_string(index=False, max_colwidth=70))
    txt = "\n".join(lines); print(txt); open(os.path.join(OUT, "cluster_summary.txt"), "w").write(txt)

if __name__ == "__main__":
    main()
