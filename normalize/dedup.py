"""Stage 3: function fingerprints and deduplication.

Every binary links the same newlib/libgcc, so identical library functions appear hundreds of times.
Each function instance gets a fingerprint: the hash of its instruction sequence with link-time
material removed (branch/jump offsets, U-type uppers, gp-relative offsets, and the low immediate of
an addi/load/store that consumes a lui/auipc result). Register numbers are kept as-is: identical
code has identical registers, and keeping them stops two merely similar functions from merging.

Within the training set one instance per fingerprint is canonical (the first by lib/prog/opt);
n_copies records how many instances it stands for and count_all sums the per-position execution
counts over all copies, so a canonical instruction carries the dynamic weight of every copy.
Held-out instances are never merged with training ones and are all kept.

Dynamic weights carried onto the canonical copy, each summed over every copy of the function:
  count_all   raw executions
  share_all   per-program normalised: each copy's executions / its program's total executions, so every
              build contributes one unit in total and a long-running program cannot dominate
  lib_share   per-library normalised: share_all further divided by the library's number of builds and by
              the number of training libraries, so every library contributes one unit in total
Static analogues for the canonical copy: n_copies (raw multiplier) and static_lib_w, the per-byte weight
that makes every library's DISTINCT static code sum to one (a body present in a library counts once there
no matter how many of its builds contain it).

Writes normalize/out/functions.parquet, normalize/out/copy_weights.parquet (the same weights broken down by
the source library of each copy, keyed by fp + func_pos), and adds fp / canonical / func_pos / count_all /
share_all / lib_share / static_lib_w / n_copies / origin to instructions.parquet.
"""
import os, hashlib
import numpy as np, polars as pl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "normalize", "out")
LINK_FREE = ("B", "J", "U")

def fingerprint(mn, fmt, rd, rs1, rs2, imm):
    toks = []; upper_written_at = {}   # reg -> index of lui/auipc that wrote it
    for i in range(len(mn)):
        m, f = mn[i], fmt[i]
        if m is None: toks.append("DATA"); continue
        keep_imm = imm[i] is not None and f not in LINK_FREE
        if keep_imm and f in ("I", "S") and rs1[i] == 3: keep_imm = False                  # gp-relative
        if keep_imm and f in ("I", "S") and rs1[i] in upper_written_at and i - upper_written_at[rs1[i]] <= 4: keep_imm = False  # lo part of an absolute address
        toks.append(f"{m},{rd[i]},{rs1[i]},{rs2[i]},{imm[i] if keep_imm else ''}")
        if f == "U" and rd[i]: upper_written_at[rd[i]] = i
        elif rd[i] in upper_written_at and f != "U": upper_written_at.pop(rd[i], None)
    return hashlib.blake2b("\n".join(toks).encode(), digest_size=8).hexdigest()

def archive_symbols():
    """Global function names defined in the libraries the toolchain links: libc/libm (newlib), libgcc, and the
    picolibc install. Used to tag each function's origin; name-based, so a library's own reimplementation
    of e.g. memset is tagged by name (that is the intent: 'this is libc code' for the static-size question)."""
    import subprocess, glob
    sets = {}
    gcc = "riscv64-unknown-elf-gcc"
    def names(path):
        out = subprocess.run(["riscv64-unknown-elf-nm", "-g", "--defined-only", path], capture_output=True, text=True).stdout
        return {l.split()[-1] for l in out.splitlines() if len(l.split()) == 3 and l.split()[1] in "TtWw"}
    for tag, lib in (("libc", "libc.a"), ("libm", "libm.a"), ("libgcc", "libgcc.a")):
        path = subprocess.run([gcc, "-march=rv32imc", "-mabi=ilp32", f"-print-file-name={lib}"], capture_output=True, text=True).stdout.strip()
        sets[tag] = names(path) if os.path.exists(path) else set()
    pico = glob.glob(os.path.join(ROOT, "corpus", "build", "picolibc", "install-Os", "lib", "libc.a"))
    sets["picolibc"] = names(pico[0]) if pico else set()
    return sets

def origin_of(name, lib, sets):
    if name is None: return "nosym"
    if lib == "picolibc" and name in sets["picolibc"]: return "picolibc"
    if name in sets["libgcc"]: return "libgcc"
    if name in sets["libm"]: return "libm"
    if name in sets["libc"]: return "libc"
    return "app"

def main():
    sets = archive_symbols()
    ins = pl.read_parquet(os.path.join(OUT, "instructions.parquet")).sort(["lib", "prog", "opt", "pc"])
    ins = ins.drop([c for c in ins.columns if c in ("fp", "canonical", "n_copies", "origin", "count_all", "share_all", "lib_share", "static_lib_w", "func_pos", "prog_total") or c.endswith("_right")])  # idempotent re-run
    ins = ins.with_columns(pl.int_range(pl.len()).over(["lib", "prog", "opt", "func_addr"]).alias("func_pos"))
    frows = []
    for key, g in ins.filter(pl.col("func_addr").is_not_null()).group_by(["lib", "prog", "opt", "func_addr"], maintain_order=True):
        fp = fingerprint(g["mnemonic"].to_list(), g["fmt"].to_list(), g["rd"].to_list(), g["rs1"].to_list(), g["rs2"].to_list(), g["imm"].to_list())
        frows.append(dict(lib=key[0], prog=key[1], opt=key[2], func_addr=key[3], role=g["role"][0], func=g["func"][0], func_idx=g["func_idx"][0],
                          origin=origin_of(g["func"][0], key[0], sets),
                          n_insns=g.height, n_bytes=int(g["len"].sum()), count_sum=int(g["count_block"].sum()), fp=fp))
    fn = pl.DataFrame(frows)
    train = fn.filter(pl.col("role") == "train").sort(["fp", "lib", "prog", "opt", "func_addr"])
    canon = train.group_by("fp").agg(pl.col("lib").first().alias("c_lib"), pl.col("prog").first().alias("c_prog"), pl.col("opt").first().alias("c_opt"), pl.col("func_addr").first().alias("c_addr"),
                                     pl.len().alias("n_copies"), pl.struct(["lib", "prog"]).n_unique().alias("n_progs"))
    fn = fn.join(canon, on="fp", how="left")
    fn = fn.with_columns(pl.when(pl.col("role") == "heldout").then(True)
                           .otherwise((pl.col("lib") == pl.col("c_lib")) & (pl.col("prog") == pl.col("c_prog")) & (pl.col("opt") == pl.col("c_opt")) & (pl.col("func_addr") == pl.col("c_addr"))).alias("canonical"),
                         pl.when(pl.col("role") == "heldout").then(1).otherwise(pl.col("n_copies")).alias("n_copies"),
                         pl.when(pl.col("role") == "heldout").then(1).otherwise(pl.col("n_progs")).alias("n_progs")).drop(["c_lib", "c_prog", "c_opt", "c_addr"])
    fn.write_parquet(os.path.join(OUT, "functions.parquet"), compression="zstd")
    # attach to instructions; weights are summed over all training copies by (fp, func_pos)
    ins = ins.join(fn.select("lib", "prog", "opt", "func_addr", "fp", "canonical", "n_copies", "origin"), on=["lib", "prog", "opt", "func_addr"], how="left")
    prog_tot = ins.group_by(["lib", "prog", "opt"]).agg(pl.col("count_block").sum().alias("prog_total"))
    lib_builds = ins.filter(pl.col("role") == "train").group_by("lib").agg(pl.struct(["prog", "opt"]).n_unique().alias("lib_builds"))
    # static, per library: each library's DISTINCT code sums to one. A function body present in a library
    # counts once there however many of its builds contain it, so a copy's weight is
    # 1 / (copies of this body in this library x distinct bytes in this library x number of libraries).
    tr_fn = fn.filter(pl.col("role") == "train")
    copies_in_lib = tr_fn.group_by(["fp", "lib"]).agg(pl.len().alias("copies_in_lib"), pl.col("n_bytes").first().alias("fp_bytes"))
    lib_distinct = copies_in_lib.group_by("lib").agg(pl.col("fp_bytes").sum().alias("lib_distinct_bytes"))
    n_libs = lib_builds.height
    ins = ins.join(prog_tot, on=["lib", "prog", "opt"], how="left").join(lib_builds, on="lib", how="left") \
             .join(copies_in_lib.select("fp", "lib", "copies_in_lib"), on=["fp", "lib"], how="left").join(lib_distinct, on="lib", how="left")
    ins = ins.with_columns((pl.col("count_block") / pl.col("prog_total").clip(lower_bound=1)).alias("_share"))
    ins = ins.with_columns((pl.col("_share") / pl.col("lib_builds") / n_libs).alias("_lib_share"),
                           (1.0 / pl.col("copies_in_lib") / pl.col("lib_distinct_bytes") / n_libs).alias("_static_lib_w"))
    agg = ins.filter(pl.col("role") == "train").group_by(["fp", "func_pos"]).agg(
        pl.col("count_block").sum().alias("count_all"), pl.col("_share").sum().alias("share_all"), pl.col("_lib_share").sum().alias("lib_share"), pl.col("_static_lib_w").sum().alias("static_lib_w"))
    # per-source-library breakdown of the same weights, for attribution: which library's programs actually
    # executed / contain this code (the canonical copy's own lib column only says where it is hosted)
    cw = ins.filter(pl.col("role") == "train").group_by(["fp", "func_pos", "lib"]).agg(
        pl.len().alias("n_copies"), pl.col("count_block").sum().alias("count"), pl.col("_share").sum().alias("share"),
        pl.col("_lib_share").sum().alias("lib_share"), pl.col("_static_lib_w").sum().alias("static_lib_w"),
        pl.struct(["prog", "opt"]).n_unique().alias("n_builds")).rename({"lib": "src_lib"})
    cw.write_parquet(os.path.join(OUT, "copy_weights.parquet"), compression="zstd")
    ins = ins.join(agg, on=["fp", "func_pos"], how="left").with_columns(
        pl.when(pl.col("role") == "heldout").then(pl.col("count_block")).otherwise(pl.col("count_all")).fill_null(pl.col("count_block")).alias("count_all"),
        pl.when(pl.col("role") == "heldout").then(pl.col("_share")).otherwise(pl.col("share_all")).fill_null(pl.col("_share")).alias("share_all"),
        pl.when(pl.col("role") == "heldout").then(pl.col("_share")).otherwise(pl.col("lib_share")).fill_null(pl.col("_lib_share")).alias("lib_share"),
        pl.when(pl.col("role") == "heldout").then(1.0).otherwise(pl.col("static_lib_w")).fill_null(0.0).alias("static_lib_w"),
        pl.col("canonical").fill_null(True), pl.col("n_copies").fill_null(1)).drop(["_share", "_lib_share", "_static_lib_w", "lib_builds", "copies_in_lib", "lib_distinct_bytes", "prog_total"])
    ins.write_parquet(os.path.join(OUT, "instructions.parquet"), compression="zstd")
    # ---- report
    tr = fn.filter(pl.col("role") == "train")
    print(f"training function instances: {tr.height}, distinct fingerprints: {tr['fp'].n_unique()}, canonical instances: {int(tr['canonical'].sum())}")
    print(f"training instructions: {ins.filter(pl.col('role')=='train').height}, after dedup (canonical only): {ins.filter((pl.col('role')=='train') & pl.col('canonical')).height}")
    print("fingerprints per common library function (per opt), training set:")
    chk = tr.filter(pl.col("func").is_in(["memset", "memcpy", "_vfprintf_r", "__udivsi3", "__sflush_r", "strlen", "malloc", "_malloc_r", "__ieee754_sqrt"])).group_by("func", "opt").agg(pl.len().alias("instances"), pl.col("fp").n_unique().alias("fps"), pl.col("lib").n_unique().alias("libs")).sort("func", "opt")
    print(chk)
    print("static instructions by origin (train, canonical) and dynamic share by origin (train, all copies):")
    tr_ins = ins.filter(pl.col("role") == "train")
    print(tr_ins.group_by("origin").agg(pl.len().alias("static_all"), pl.col("canonical").sum().alias("static_canonical"), (pl.col("count_block").sum() / tr_ins["count_block"].sum() * 100).round(1).alias("dynamic_pct")).sort("static_all", descending=True))
    print("functions that split into several fingerprints (same name, same lib count): first differing token")
    multi = tr.group_by("func", "opt").agg(pl.col("fp").n_unique().alias("fps"), pl.len().alias("inst")).filter((pl.col("fps") > 1) & (pl.col("inst") > 20)).sort("inst", descending=True).head(4)
    for r in multi.iter_rows(named=True):
        insts = tr.filter((pl.col("func") == r["func"]) & (pl.col("opt") == r["opt"])).group_by("fp").agg(pl.col("lib").first(), pl.col("prog").first(), pl.col("func_addr").first(), pl.len()).sort("len", descending=True).head(2)
        seqs = []
        for row in insts.iter_rows(named=True):
            g = ins.filter((pl.col("lib") == row["lib"]) & (pl.col("prog") == row["prog"]) & (pl.col("opt") == r["opt"]) & (pl.col("func_addr") == row["func_addr"])).sort("pc")
            seqs.append((row, [f"{m} rd={a} rs1={b} rs2={c} imm={d}" for m, a, b, c, d in zip(g["mnemonic"], g["rd"], g["rs1"], g["rs2"], g["imm"])]))
        (r0, s0), (r1, s1) = seqs[0], seqs[1]
        diff = next(((i, x, y) for i, (x, y) in enumerate(zip(s0, s1)) if x != y), None)
        print(f"  {r['func']}/{r['opt']}: {r['fps']} fps over {r['inst']} instances; lengths {len(s0)} vs {len(s1)}; first diff at {diff[0] if diff else None}: {diff[1] if diff else ''} | {diff[2] if diff else ''}  ({r0['lib']}/{r0['prog']} vs {r1['lib']}/{r1['prog']})")
    print("most-copied fingerprints:")
    print(tr.filter(pl.col("canonical")).sort("n_copies", descending=True).select("func", "opt", "n_insns", "n_copies", "n_progs", "lib").head(10))

if __name__ == "__main__":
    main()
