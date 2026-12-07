"""Week-3 baseline 1: n-gram ranking of 2/3/4-instruction windows under three weighting schemes, with
source-library attribution and concentration diagnostics.

Schemes (dynamic): raw = executions summed over all copies; prog = per-program normalised (each build is one
unit); lib = per-library normalised (each training library is one unit). Static: raw = bytes x copies;
lib = per-library normalised bytes.

For each pattern we also record where its weight comes from: the number of source libraries and builds it
appears in, the top source library and its fraction of the pattern's lib-normalised weight, and the top
build's fraction of per-program weight. A pattern with top_lib_frac near 1 from a library that is small in
raw terms is a small-library artefact and is flagged.

A `robust` flag marks patterns present in at least 7 of the 10 training libraries with no library above
60% of the weight; the candidate list for the hardware filter should prefer these.

A fourth dynamic scheme, trim, is the per-library weight with each pattern's single largest source library
removed: a pattern that nine libraries agree on keeps most of its weight, one that a single small library
drives loses it. Static has the same trimmed variant.

Held-out weights (Embench-IoT, CoreMark) are attached for later scoring but never influence the ranking.

Outputs: baselines/out/ngram_k{2,3,4}.tsv (full ranked tables), baselines/out/ngram_summary.txt.
"""
import os, polars as pl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); OUT = os.path.join(ROOT, "baselines", "out"); os.makedirs(OUT, exist_ok=True)
TOPN = 25

def main():
    w = pl.read_parquet(os.path.join(NOUT, "windows.parquet"))
    cw = pl.read_parquet(os.path.join(NOUT, "copy_weights.parquet"))
    tr = w.filter(pl.col("role") == "train"); ho = w.filter(pl.col("role") == "heldout")
    origin = pl.read_parquet(os.path.join(NOUT, "functions.parquet")).select("fp", "origin").drop_nulls("fp").unique(subset="fp", keep="first")
    lines = []
    for k in (2, 3, 4):
        tk = tr.filter(pl.col("k") == k)
        # per-pattern, per-source-library weights via the copy table
        src = tk.select("pattern", "pattern_id", "fp", "func_pos", "n_bytes", "k", "n_ext_src", "n_written", "n_live_out", "intermediates_dead", "n_mem", "cf_last", "has_sp", "has_gp") \
                .join(cw, on=["fp", "func_pos"], how="inner")
        # Robustness judged on application code alone (2026-11-23 review): newlib and libgcc are linked into every
        # program, so a libc idiom "executes in all ten libraries" by construction. app_share is the share of the
        # pattern's per-library weight that comes from application functions, n_libs_exec_app the libraries
        # whose own code executes it.
        app = src.join(origin, on="fp", how="left").filter(pl.col("origin") == "app").group_by(["pattern_id", "src_lib"]).agg(pl.col("lib_share").sum().alias("w"))
        app = app.group_by("pattern_id").agg(pl.col("w").sum().alias("dyn_lib_app"), (pl.col("w") > 0).sum().alias("n_libs_exec_app"),
                                             (pl.col("w").max() / pl.col("w").sum()).alias("top_lib_frac_app"))
        per_lib = src.group_by(["pattern_id", "src_lib"]).agg(pl.col("count").sum().alias("dyn_raw"), pl.col("share").sum().alias("dyn_prog"), pl.col("lib_share").sum().alias("dyn_lib"),
                                                               (pl.col("n_bytes") * pl.col("n_copies")).sum().alias("static_raw"), (pl.col("n_bytes") * pl.col("static_lib_w")).sum().alias("static_lib"),
                                                               pl.col("n_builds").sum().alias("n_builds"))
        tot = per_lib.group_by("pattern_id").agg(pl.col("dyn_raw").sum(), pl.col("dyn_prog").sum(), pl.col("dyn_lib").sum(), pl.col("static_raw").sum(), pl.col("static_lib").sum(),
                                                 pl.col("n_builds").sum(), pl.col("src_lib").n_unique().alias("n_libs"), (pl.col("dyn_lib") > 0).sum().alias("n_libs_exec"),
                                                 pl.col("src_lib").sort_by("dyn_lib", descending=True).first().alias("top_lib"),
                                                 (pl.col("dyn_lib").max() / pl.col("dyn_lib").sum()).alias("top_lib_frac"),
                                                 pl.col("src_lib").sort_by("static_lib", descending=True).first().alias("top_lib_static"),
                                                 (pl.col("static_lib").max() / pl.col("static_lib").sum()).alias("top_lib_static_frac"),
                                                 (pl.col("dyn_lib").sum() - pl.col("dyn_lib").max()).alias("dyn_trim"),
                                                 (pl.col("static_lib").sum() - pl.col("static_lib").max()).alias("static_trim"))
        meta = tk.group_by("pattern_id").agg(pl.col("pattern").first(), pl.len().alias("occ_canonical"), pl.col("intermediates_dead").mean().alias("dead_frac"),
                                             pl.col("n_ext_src").first(), pl.col("n_written").first(), pl.col("n_live_out").mean().alias("live_out_mean"), pl.col("n_mem").first(), pl.col("cf_last").first(), pl.col("has_sp").first(), pl.col("has_gp").first())
        hk = ho.filter(pl.col("k") == k).group_by("pattern_id").agg(pl.col("count_self").sum().alias("heldout_dyn"), pl.col("share_all").sum().alias("heldout_prog"), pl.col("n_bytes").sum().alias("heldout_static"), pl.struct(["prog", "opt"]).n_unique().alias("heldout_builds"))
        t = meta.join(tot, on="pattern_id").join(hk, on="pattern_id", how="left").join(app, on="pattern_id", how="left").fill_null(0)
        t = t.with_columns((pl.col("dyn_lib_app") / pl.col("dyn_lib").clip(lower_bound=1e-18)).alias("app_share"),
                           ((pl.col("n_libs_exec_app") >= 7) & (pl.col("top_lib_frac_app") <= 0.6)).alias("robust_app"))
        # raw size of each library, to tell "small library owns this pattern" from "big library owns this pattern"
        lib_raw = per_lib.group_by("src_lib").agg(pl.col("dyn_raw").sum().alias("lib_dyn_raw")).with_columns((pl.col("lib_dyn_raw") / pl.col("lib_dyn_raw").sum()).alias("lib_raw_frac"))
        t = t.join(lib_raw.select(pl.col("src_lib").alias("top_lib"), "lib_raw_frac"), on="top_lib", how="left")
        t = t.with_columns(((pl.col("top_lib_frac") > 0.5) & (pl.col("lib_raw_frac") < 0.05)).alias("small_lib_dominated"),
                           ((pl.col("n_libs") >= 7) & (pl.col("top_lib_frac") <= 0.6)).alias("robust"),            # static presence in most libraries, no single owner
                           ((pl.col("n_libs_exec") >= 7) & (pl.col("top_lib_frac") <= 0.6)).alias("robust_dyn"))   # executed in most libraries, no single owner
        for col in ("dyn_raw", "dyn_prog", "dyn_lib", "dyn_trim", "static_raw", "static_lib", "static_trim"):
            t = t.with_columns(pl.col(col).rank(descending=True).cast(pl.Int32).alias("rank_" + col))
        t = t.sort("dyn_lib", descending=True)
        t.write_csv(os.path.join(OUT, f"ngram_k{k}.tsv"), separator="\t")
        # ---- summary
        lines.append(f"\n===== k={k}: {t.height} distinct patterns; {int(t['small_lib_dominated'].sum())} flagged small-library-dominated")
        for col in ("dyn_trim", "dyn_lib", "dyn_prog", "dyn_raw", "static_trim", "static_lib", "static_raw"):
            top = t.sort(col, descending=True).head(TOPN)
            lines.append(f"\n-- top {TOPN} by {col}")
            lines.append(top.select("pattern", col, "n_libs", "n_libs_exec", "top_lib", pl.col("top_lib_frac").round(2), "small_lib_dominated", "robust_dyn", "rank_dyn_raw", "rank_dyn_trim", pl.col("dead_frac").round(2), "heldout_builds").to_pandas().to_string(index=False, max_colwidth=60))
        # rank stability across schemes among the top-25 of each
        tops = {c: set(t.sort(c, descending=True).head(TOPN)["pattern_id"]) for c in ("dyn_trim", "dyn_lib", "dyn_prog", "dyn_raw")}
        lines.append(f"\n-- top-{TOPN} overlap: trim∩lib={len(tops['dyn_trim']&tops['dyn_lib'])} trim∩raw={len(tops['dyn_trim']&tops['dyn_raw'])} lib∩prog={len(tops['dyn_lib']&tops['dyn_prog'])} lib∩raw={len(tops['dyn_lib']&tops['dyn_raw'])} all4={len(tops['dyn_trim']&tops['dyn_lib']&tops['dyn_prog']&tops['dyn_raw'])}")
        lines.append(f"-- robust_dyn (executed in >=7 libraries, top library <=60%) in the top {TOPN}: trim={int(t.sort('dyn_trim', descending=True).head(TOPN)['robust_dyn'].sum())} lib={int(t.sort('dyn_lib', descending=True).head(TOPN)['robust_dyn'].sum())} raw={int(t.sort('dyn_raw', descending=True).head(TOPN)['robust_dyn'].sum())}")
        topt = t.sort("dyn_trim", descending=True).head(TOPN)
        lines.append(f"-- judged on application code alone: robust_app in the top {TOPN} by dyn_trim: {int(topt['robust_app'].sum())}; "
                     f"mostly library code (app_share < 0.15): {int((topt['app_share'] < 0.15).sum())}")
        lines.append(topt.filter(pl.col("app_share") < 0.15).select("pattern", pl.col("dyn_trim").round(5), pl.col("app_share").round(2), "n_libs_exec", "n_libs_exec_app", "robust_dyn", "robust_app").to_pandas().to_string(index=False, max_colwidth=60))
        lines.append(f"-- robust (>=7 libraries, top library <=60%) in the top {TOPN}: trim={int(t.sort('dyn_trim', descending=True).head(TOPN)['robust'].sum())} lib={int(t.sort('dyn_lib', descending=True).head(TOPN)['robust'].sum())} raw={int(t.sort('dyn_raw', descending=True).head(TOPN)['robust'].sum())}")
        lines.append(f"-- small-library-dominated patterns in the top {TOPN}: lib={int(t.sort('dyn_lib', descending=True).head(TOPN)['small_lib_dominated'].sum())} trim={int(t.sort('dyn_trim', descending=True).head(TOPN)['small_lib_dominated'].sum())} raw={int(t.sort('dyn_raw', descending=True).head(TOPN)['small_lib_dominated'].sum())}")
        # what the flagged patterns look like, and which small libraries produce them
        fl = t.filter(pl.col("small_lib_dominated")).sort("dyn_lib", descending=True)
        lines.append(f"\n-- small-library-dominated patterns in the top 200 by dyn_lib: {fl.filter(pl.col('rank_dyn_lib') <= 200).height}; by library: " + str(fl.filter(pl.col('rank_dyn_lib') <= 200).group_by('top_lib').agg(pl.len()).sort('len', descending=True).to_dict(as_series=False)))
        lines.append(fl.filter(pl.col("rank_dyn_lib") <= 200).head(12).select("pattern", "top_lib", pl.col("top_lib_frac").round(2), "rank_dyn_lib", "rank_dyn_raw", "n_libs").to_pandas().to_string(index=False, max_colwidth=60))
    txt = "\n".join(lines); open(os.path.join(OUT, "ngram_summary.txt"), "w").write(txt); print(txt)

if __name__ == "__main__":
    main()
