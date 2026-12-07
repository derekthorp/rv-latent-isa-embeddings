"""Week-4 step 1: a canonical dataflow-graph key per window pattern (equivalence levels 1-3).

Two windows are the same computation when their dataflow graphs are isomorphic after normalising what the
hardware does not care about:
  1. register names          (roles, already in the pattern text)
  2. order of independent instructions, and commutative operand order
  3. immediate VALUES         (an immediate becomes a field "#"; its width is recorded per key)
Destination placement (in-place vs fresh register) and opcode identity are NOT normalised: they change
what a fused instruction must be able to do.

Key construction: parse the pattern into instructions with destination/source roles and an immediate slot;
build the dependency DAG (read-after-write, write-after-write, write-after-read on roles; memory operations
keep their relative order); enumerate every topological order (<= 4! = 24); serialise each with roles
renamed by first appearance (sources before destination), commutative sources ordered seen-first, and
immediates replaced by "#"; the key is the lexicographically smallest serialisation.

Then the n-gram weights are re-aggregated per key, with source-library attribution through copy_weights,
so the key ranking is directly comparable with the per-pattern ranking.

Outputs: baselines/out/canon_keys.tsv (pattern -> key, widths), canon_k{2,3,4}.tsv (ranked keys with
members), canon_summary.txt.
"""
import os, re, itertools
from collections import defaultdict
import polars as pl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); OUT = os.path.join(ROOT, "baselines", "out"); os.makedirs(OUT, exist_ok=True)
LOADS = {"lb", "lh", "lw", "lbu", "lhu"}; STORES = {"sb", "sh", "sw"}
BRANCHES = {"beq", "bne", "blt", "bge", "bltu", "bgeu"}
COMMUTATIVE = {"add", "and", "or", "xor", "mul", "mulh", "mulhu"}
LITERAL = {"x0", "ra", "sp", "gp", "tp"}
TOPN = 25
REG = r"(r\d+|x0|ra|sp|gp|tp)"

class Ins:
    __slots__ = ("mn", "dst", "srcs", "imm", "form", "mem", "extra")
    def __init__(self, mn, dst, srcs, imm, form, mem, extra=None):
        self.mn, self.dst, self.srcs, self.imm, self.form, self.mem, self.extra = mn, dst, srcs, imm, form, mem, extra

def parse(text):
    """One abstracted instruction -> Ins. Returns None for forms we do not model (data, unimp)."""
    mn, _, ops = text.partition(" ")
    if mn == "mv":
        d, s = ops.split(","); return Ins("mv", d, [s], None, "mv", False)
    if mn in LOADS:
        m = re.fullmatch(rf"{REG},([^(]+)\(({REG})\)", ops); return Ins(mn, m.group(1), [m.group(3)], m.group(2), "load", True)
    if mn in STORES:
        m = re.fullmatch(rf"{REG},([^(]+)\(({REG})\)", ops); return Ins(mn, None, [m.group(3), m.group(1)], m.group(2), "store", True)   # srcs: base, value
    if mn in BRANCHES:
        a, b = ops.split(","); return Ins(mn, None, [a, b], None, "branch", False)
    if mn == "jal": return Ins(mn, ops, [], None, "jal", False)
    if mn == "jalr":
        d, s, imm = ops.split(","); return Ins(mn, d, [s], imm, "jalr", False)
    if mn in ("lui", "auipc"):
        d, imm = ops.split(","); return Ins(mn, d, [], imm, "upper", False)
    if mn.startswith("csrr"):
        parts = ops.split(","); d, csr, s = parts[0], parts[1], parts[2]
        if mn.endswith("i"): return Ins(mn, d, [], s, "csri", False, extra=csr)
        return Ins(mn, d, [s], None, "csr", False, extra=csr)
    if not ops: return Ins(mn, None, [], None, "sys", False)
    parts = ops.split(",")
    if len(parts) == 3 and re.fullmatch(REG, parts[2]): return Ins(mn, parts[0], [parts[1], parts[2]], None, "R", False)
    if len(parts) == 3: return Ins(mn, parts[0], [parts[1]], parts[2], "I", False)
    return None

def reads(i): return [s for s in i.srcs if s != "x0"]
def writes(i): return i.dst if i.dst not in (None, "x0") else None

def deps(ins):
    """Edges j -> k meaning k must stay after j."""
    n = len(ins); after = [set() for _ in range(n)]
    for k in range(n):
        for j in range(k):
            wj, wk = writes(ins[j]), writes(ins[k])
            if (wj is not None and wj in reads(ins[k])) or (wk is not None and wk in reads(ins[j])) or (wj is not None and wj == wk) \
               or (ins[j].mem and ins[k].mem and not (ins[j].form == "load" and ins[k].form == "load")) \
               or ins[j].form in ("branch", "jal", "jalr", "sys") or ins[k].form in ("branch", "jal", "jalr", "sys"):
                after[k].add(j)
    return after

def serialise(order, ins):
    names = {}
    def R(x):
        if x in LITERAL: return x
        if x not in names: names[x] = f"r{len(names)}"
        return names[x]
    out = []
    for idx in order:
        i = ins[idx]; imm = "#" if i.imm is not None else None
        if i.form == "mv": out.append(f"mv {R(i.srcs[0])}>{R(i.dst)}"); continue
        if i.form == "R":
            a, b = i.srcs
            if i.mn in COMMUTATIVE:
                seen_a, seen_b = (a in names or a in LITERAL), (b in names or b in LITERAL)
                if seen_b and not seen_a: a, b = b, a
                elif seen_a and seen_b and a not in LITERAL and b not in LITERAL and names[b] < names[a]: a, b = b, a
            out.append(f"{i.mn} {R(a)},{R(b)}>{R(i.dst)}"); continue
        if i.form == "I": out.append(f"{i.mn} {R(i.srcs[0])},#>{R(i.dst)}"); continue
        if i.form == "load": out.append(f"{i.mn} [{R(i.srcs[0])}+#]>{R(i.dst)}"); continue
        if i.form == "store": out.append(f"{i.mn} {R(i.srcs[1])}>[{R(i.srcs[0])}+#]"); continue
        if i.form == "branch": out.append(f"{i.mn} {R(i.srcs[0])},{R(i.srcs[1])}"); continue
        if i.form == "jal": out.append(f"jal >{R(i.dst)}"); continue
        if i.form == "jalr": out.append(f"jalr {R(i.srcs[0])},#>{R(i.dst)}"); continue
        if i.form == "upper": out.append(f"{i.mn} #>{R(i.dst)}"); continue
        if i.form == "csr": out.append(f"{i.mn} {i.extra},{R(i.srcs[0])}>{R(i.dst)}"); continue
        if i.form == "csri": out.append(f"{i.mn} {i.extra},#>{R(i.dst)}"); continue
        out.append(i.mn)
    return " ; ".join(out)

def linear_extensions(after):
    n = len(after)
    for perm in itertools.permutations(range(n)):
        pos = {v: p for p, v in enumerate(perm)}
        if all(pos[j] < pos[k] for k in range(n) for j in after[k]): yield perm

def imm_width(tok):
    if tok is None: return 0
    if tok in ("s", "g", "lo"): return 12
    if tok == "u": return 20
    if tok.startswith("b"): return int(tok[1:])
    try:
        v = int(tok); return 1 if v in (0, -1) else (v.bit_length() + 1 if v >= 0 else (-v - 1).bit_length() + 1)
    except ValueError: return 12   # csr names etc.

def key_of(pattern):
    ins = [parse(t) for t in pattern.split(" ; ")]
    if any(i is None for i in ins): return None, None
    after = deps(ins)
    key = min(serialise(o, ins) for o in linear_extensions(after))
    widths = tuple(imm_width(i.imm) for i in ins)   # in ORIGINAL order; max'ed per key below by position in key order
    return key, widths

def main():
    w = pl.read_parquet(os.path.join(NOUT, "windows.parquet"))
    cw = pl.read_parquet(os.path.join(NOUT, "copy_weights.parquet"))
    pats = w.select("pattern_id", "pattern", "k").unique()
    keys = []; widths = {}
    # Immediate widths come from TRAINING patterns only: a key's width is what a candidate instruction would be
    # given, and learned/funnel.py tests held-out matches against it. The first version took the maximum over
    # held-out patterns too, so the test never bound (weeks 1-3 review).
    train_ids = set(w.filter(pl.col("role") == "train")["pattern_id"].unique().to_list())
    for pid, pat, k in pats.iter_rows():
        key, wd = key_of(pat)
        keys.append((pid, key))
        if key is not None and pid in train_ids: widths[key] = max(widths.get(key, 0), max(wd))
    kd = pl.DataFrame(keys, schema=["pattern_id", "dfg_key"], orient="row")
    pats = pats.join(kd, on="pattern_id").with_columns(pl.col("dfg_key").map_elements(lambda k: widths.get(k, 0), return_dtype=pl.Int64).alias("imm_width_max"))
    pats.write_csv(os.path.join(OUT, "canon_keys.tsv"), separator="\t"); pats.write_parquet(os.path.join(OUT, "canon_keys.parquet"))
    lines = [f"patterns: {pats.height}, keys: {pats['dfg_key'].n_unique()}, unparsed: {pats['dfg_key'].null_count()}"]
    ng_all = {k: pl.read_csv(os.path.join(OUT, f"ngram_k{k}.tsv"), separator="\t") for k in (2, 3, 4)}
    tr = w.filter(pl.col("role") == "train"); ho = w.filter(pl.col("role") == "heldout")
    for k in (2, 3, 4):
        pk = pats.filter(pl.col("k") == k).drop_nulls("dfg_key")
        tk = tr.filter(pl.col("k") == k).join(pk.select("pattern_id", "dfg_key"), on="pattern_id", how="inner")
        src = tk.select("dfg_key", "fp", "func_pos", "n_bytes").join(cw, on=["fp", "func_pos"], how="inner")
        per_lib = src.group_by(["dfg_key", "src_lib"]).agg(pl.col("count").sum().alias("dyn_raw"), pl.col("share").sum().alias("dyn_prog"), pl.col("lib_share").sum().alias("dyn_lib"),
                                                           (pl.col("n_bytes") * pl.col("n_copies")).sum().alias("static_raw"), (pl.col("n_bytes") * pl.col("static_lib_w")).sum().alias("static_lib"))
        tot = per_lib.group_by("dfg_key").agg(pl.col("dyn_raw").sum(), pl.col("dyn_prog").sum(), pl.col("dyn_lib").sum(), pl.col("static_raw").sum(), pl.col("static_lib").sum(),
                                              pl.col("src_lib").n_unique().alias("n_libs"), (pl.col("dyn_lib") > 0).sum().alias("n_libs_exec"),
                                              pl.col("src_lib").sort_by("dyn_lib", descending=True).first().alias("top_lib"), (pl.col("dyn_lib").max() / pl.col("dyn_lib").sum()).alias("top_lib_frac"),
                                              (pl.col("dyn_lib").sum() - pl.col("dyn_lib").max()).alias("dyn_trim"), (pl.col("static_lib").sum() - pl.col("static_lib").max()).alias("static_trim"))
        # members: distinct patterns per key, best member's per-pattern rank, member list
        ng = ng_all[k].select("pattern", "pattern_id", pl.col("rank_dyn_trim").alias("member_rank_trim"), pl.col("dyn_trim").alias("member_dyn_trim"))
        mem = pk.join(ng, on="pattern_id", how="left").group_by("dfg_key").agg(pl.len().alias("n_members"), pl.col("member_rank_trim").min().alias("best_member_rank"),
                                                                                 pl.col("pattern").sort_by("member_dyn_trim", descending=True).head(4).str.join(" | ").alias("top_members"),
                                                                                 pl.col("imm_width_max").first())
        hk = ho.filter(pl.col("k") == k).join(pk.select("pattern_id", "dfg_key"), on="pattern_id", how="inner").group_by("dfg_key").agg(pl.col("count_self").sum().alias("heldout_dyn"), pl.struct(["prog", "opt"]).n_unique().alias("heldout_builds"))
        t = tot.join(mem, on="dfg_key").join(hk, on="dfg_key", how="left").fill_null(0)
        t = t.with_columns(((pl.col("n_libs_exec") >= 7) & (pl.col("top_lib_frac") <= 0.6)).alias("robust_dyn"))
        for col in ("dyn_raw", "dyn_lib", "dyn_trim", "static_lib", "static_trim"):
            t = t.with_columns(pl.col(col).rank(descending=True).cast(pl.Int32).alias("rank_" + col))
        t = t.sort("dyn_trim", descending=True); t.write_csv(os.path.join(OUT, f"canon_k{k}.tsv"), separator="\t")
        lines.append(f"\n===== k={k}: {pk.height} patterns -> {t.height} keys ({pk.height / t.height:.2f} patterns per key); keys with >=2 members: {int((t['n_members'] >= 2).sum())}")
        lines.append(f"-- top {TOPN} keys by dyn_trim (gain = best member's per-pattern rank minus key rank)")
        show = t.head(TOPN).with_columns((pl.col("best_member_rank") - pl.col("rank_dyn_trim")).alias("rank_gain"))
        lines.append(show.select("dfg_key", pl.col("dyn_trim").round(5), "n_members", "best_member_rank", "rank_gain", "n_libs_exec", pl.col("top_lib_frac").round(2), "robust_dyn", "imm_width_max", "heldout_builds").to_pandas().to_string(index=False, max_colwidth=58))
        lines.append(f"-- keys in the top {TOPN} that no single member put in the per-pattern top {TOPN} (what canonicalisation surfaces):")
        new = show.filter(pl.col("best_member_rank") > TOPN)
        lines.append(new.select("dfg_key", "rank_dyn_trim", "n_members", "best_member_rank", "top_members").to_pandas().to_string(index=False, max_colwidth=120))
        lines.append(f"-- static_trim top 10 keys:")
        lines.append(t.sort("static_trim", descending=True).head(10).select("dfg_key", pl.col("static_trim").round(4), "n_members", "rank_dyn_trim").to_pandas().to_string(index=False, max_colwidth=58))
    txt = "\n".join(lines); open(os.path.join(OUT, "canon_summary.txt"), "w").write(txt); print(txt)

if __name__ == "__main__":
    main()
