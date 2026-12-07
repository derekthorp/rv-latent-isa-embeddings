"""Week-2 report: per-field empirical entropy vs encoded width, and top-mnemonic frequency tables
(static and dynamic) in the style of Waterman's RVC thesis (UCB/EECS-2011-63, tables 3.x).
Reads normalize/out/instructions.parquet; writes normalize/out/report/*.tsv and entropy.png.
"""
import os, math
import polars as pl
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "normalize", "out", "report"); os.makedirs(OUT, exist_ok=True)

def H(series: pl.Series, weights: pl.Series | None = None) -> float:
    df = pl.DataFrame({"v": series, "w": weights if weights is not None else pl.Series([1] * len(series))}).drop_nulls()
    p = df.group_by("v").agg(pl.col("w").cast(pl.Float64).sum()).select((pl.col("w") / pl.col("w").sum()).alias("p"))["p"]
    p = p.filter(p > 0)
    return float(-(p * p.log(2)).sum())

def main():
    d = pl.read_parquet(os.path.join(ROOT, "normalize", "out", "instructions.parquet")).filter(~pl.col("is_data"))
    # training view: canonical function instances only (each distinct function body counted once statically),
    # dynamic weight = count_all (summed over every copy of that body)
    train = d.filter((pl.col("role") == "train") & pl.col("canonical")).with_columns(pl.col("count_all").alias("count"))
    # ---- by origin: how much of the static and dynamic corpus is application code vs. library code
    og = train.group_by("origin").agg(pl.len().alias("static_insns"), pl.col("len").sum().alias("static_bytes"), pl.col("count").sum().alias("dynamic"))
    og = og.with_columns((pl.col("static_insns") / pl.col("static_insns").sum() * 100).round(1).alias("static_pct"), (pl.col("dynamic") / pl.col("dynamic").sum() * 100).round(1).alias("dynamic_pct")).sort("static_insns", descending=True)
    og.write_csv(os.path.join(OUT, "origin.tsv"), separator="\t"); print(og)
    # ---- block statistics
    b = pl.read_parquet(os.path.join(ROOT, "normalize", "out", "blocks.parquet"))
    bt = b.filter(pl.col("role") == "train")
    bs = pl.DataFrame({"stat": ["blocks", "executed_blocks", "median_insns", "p90_insns", "frac_len1", "frac_len2", "frac_len3", "frac_len4plus", "raw_nonuniform_executed"],
                       "value": [float(bt.height), float((bt["count_max"] > 0).sum()), float(bt["n_insns"].median()), float(bt["n_insns"].quantile(0.9)),
                                 float((bt["n_insns"] == 1).mean()), float((bt["n_insns"] == 2).mean()), float((bt["n_insns"] == 3).mean()), float((bt["n_insns"] >= 4).mean()),
                                 float(((~bt["uniform"]) & (bt["count_max"] > 0)).sum())]})
    bs.write_csv(os.path.join(OUT, "blocks.tsv"), separator="\t"); print(bs)
    # ---- top mnemonics, static (occurrences) and dynamic (executions), train set only
    stat = train.group_by("mnemonic").agg(pl.len().alias("static"), pl.col("count").sum().alias("dynamic"))
    stat = stat.with_columns((pl.col("static") / pl.col("static").sum() * 100).alias("static_pct"), (pl.col("dynamic") / pl.col("dynamic").sum() * 100).alias("dynamic_pct"))
    stat.sort("static", descending=True).write_csv(os.path.join(OUT, "mnemonics_static.tsv"), separator="\t")
    stat.sort("dynamic", descending=True).write_csv(os.path.join(OUT, "mnemonics_dynamic.tsv"), separator="\t")
    # ---- compressed share
    comp = train.group_by("opt", "origin").agg((pl.col("len") == 2).mean().alias("frac_16bit_static"),
                                               (((pl.col("len") == 2).cast(pl.UInt64) * pl.col("count")).sum() / pl.col("count").sum()).alias("frac_16bit_dynamic"), pl.len().alias("n")).sort("opt", "origin")
    comp.write_csv(os.path.join(OUT, "compressed_share.tsv"), separator="\t")
    # ---- per-field entropy vs encoded width (32-bit view after expansion), by format
    rows = []
    fields = [("opcode/mnemonic", "mnemonic", None), ("rd", "rd", 5), ("rs1", "rs1", 5), ("rs2", "rs2", 5), ("imm", "imm", None)]
    IMM_WIDTH = {"I": 12, "S": 12, "B": 13, "U": 20, "J": 21}
    for fmt in ["R", "I", "S", "B", "U", "J"]:
        sub = train.filter(pl.col("fmt") == fmt)
        if sub.height == 0: continue
        for label, col, width in fields:
            s = sub[col]
            if s.null_count() == s.len(): continue
            w = width if width is not None else (IMM_WIDTH.get(fmt) if col == "imm" else 7)
            if col == "imm" and fmt == "I" and sub.filter(pl.col("mnemonic").is_in(["slli", "srli", "srai"])).height: pass
            rows.append(dict(fmt=fmt, field=label, encoded_bits=w, n=sub.height,
                             H_static=round(H(s), 3), H_dynamic=round(H(s, sub["count"]), 3)))
    ent = pl.DataFrame(rows)
    # whole-instruction entropy: how many bits does an instruction carry vs the 32 it is given after expansion
    whole = train.select(pl.concat_str(["mnemonic", pl.col("rd").cast(pl.Utf8).fill_null("-"), pl.col("rs1").cast(pl.Utf8).fill_null("-"), pl.col("rs2").cast(pl.Utf8).fill_null("-"), pl.col("imm").cast(pl.Utf8).fill_null("-")], separator="|").alias("k"), "count", "len")
    rows.append(dict(fmt="ALL", field="whole instruction (unigram)", encoded_bits=32, n=whole.height, H_static=round(H(whole["k"]), 3), H_dynamic=round(H(whole["k"], whole["count"]), 3)))
    rows.append(dict(fmt="ALL", field="whole instruction, bits actually encoded (RVC mix)", encoded_bits=round(float((whole["len"] * 8).mean()), 2), n=whole.height, H_static=None, H_dynamic=None))
    ent = pl.DataFrame(rows); ent.write_csv(os.path.join(OUT, "field_entropy.tsv"), separator="\t")
    # ---- plot
    e = ent.filter(pl.col("fmt") != "ALL")
    fig, ax = plt.subplots(figsize=(10, 5))
    labels = [f"{r['fmt']}.{r['field']}" for r in e.iter_rows(named=True)]
    x = range(len(labels))
    ax.bar([i - 0.3 for i in x], e["encoded_bits"], width=0.3, label="encoded width (bits)", color="#A9B4C2")
    ax.bar([i for i in x], e["H_static"], width=0.3, label="entropy, static", color="#0D7C72")
    ax.bar([i + 0.3 for i in x], e["H_dynamic"], width=0.3, label="entropy, dynamic", color="#A2561F")
    ax.set_xticks(list(x)); ax.set_xticklabels(labels, rotation=60, ha="right", fontsize=8); ax.set_ylabel("bits"); ax.legend()
    ax.set_title("RV32IMC training corpus: field entropy vs. encoded width (after RVC expansion)")
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "entropy.png"), dpi=130)
    print(ent); print(stat.sort("static", descending=True).head(25)); print(comp)

if __name__ == "__main__":
    main()
