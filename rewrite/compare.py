"""Compare a rewriter variant with the baseline on the held-out suite (week 5 verification).

For every (lib, prog, opt) in rewrite/out/baseline: stdout byte-identical to the variant's (CoreMark's three
timing lines, which come from rdcycle under pk and so count retired instructions, are masked and reported
separately), ELF hash identical (expected for the `null` variant only), dynamic user instructions before and
after (summed pc.tsv counts), .text bytes of the ELF and of the program's own objects (app-only, <elf>.apptext),
rewritten sites per form (<elf>.rewrite.tsv), and sh{1,2,3}add occurrences in the ELF's disassembly (the
compiler route, variant zba-gcc; a cross-check of sites_a1 for a1). Savings are computed only for builds whose
variant run exited 0 with (masked) identical stdout; the others are listed as failures. Also checks the
baseline against the committed corpus manifests and count tables.

usage: compare.py VARIANT [--baseline baseline]   -> rewrite/out/compare_VARIANT.tsv and a summary
"""
import argparse, os, sys, re, subprocess, shutil
from collections import Counter, defaultdict
import polars as pl
from elftools.elf.elffile import ELFFile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from predict import app_funcs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBS = ("embench-iot", "coremark")
TIMING = re.compile(rb"^(Total ticks|Total time \(secs\)|Iterations/Sec)\s*:.*$", re.M)
# Lines CoreMark derives from the tick count alone (pk's clock() is not a timer: the committed baseline reads 0
# ticks at -O2): the under-10-seconds warning and the summary line it flips. CRC mismatches print their own
# "[n]ERROR! ... crc" lines, which stay compared.
TIMING_DERIVED = re.compile(rb"^(ERROR! Must execute for at least 10 secs.*|Errors detected|Correct operation validated.*|CoreMark 1\.0 : .*)\n?", re.M)
OBJDUMP = shutil.which("riscv64-unknown-elf-objdump") or os.path.join(ROOT, "toolchain", "rv32imc", "bin", "riscv32-unknown-elf-objdump")

def manifest(root, lib):
    p = os.path.join(root, "corpus", "builds", f"{lib}.tsv")
    return pl.read_csv(p, separator="\t", infer_schema_length=0) if os.path.exists(p) else None

def read(path):
    return open(path, "rb").read() if path and os.path.exists(path) else None

def sites(elf):
    c = Counter(); p = elf + ".rewrite.tsv"
    if os.path.exists(p):
        for line in open(p):
            f, pat, form, n = line.rstrip("\n").split("\t"); c[(pat, form)] += int(n)
    return c

def apptext(elf, lib, prog, opt):
    """Linked bytes of the program's own functions: the sum of FUNC symbol sizes in the ELF for the names found in
    the null variant's objects (predict.app_funcs). Linked, not object, bytes: linker relaxation shrinks app code
    by up to 40% (gp-relative addressing), and the week-4 funnel's app-only column is on linked bytes too. The
    wrapper's <elf>.apptext (object .text before relaxation) is kept only as a cross-check."""
    names = app_funcs(lib, prog, opt)
    if not names or not os.path.exists(elf): return None
    with open(elf, "rb") as fh:
        st = ELFFile(fh).get_section_by_name(".symtab")
        return sum(s["st_size"] for s in st.iter_symbols() if s["st_info"]["type"] == "STT_FUNC" and s.name in names)

def shadd_count(elf):
    if not os.path.exists(elf) or not os.path.exists(OBJDUMP): return None
    out = subprocess.run([OBJDUMP, "-d", elf], capture_output=True, text=True).stdout
    return len(re.findall(r"\tsh[123]add\t", out))

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("variant"); ap.add_argument("--baseline", default="baseline"); a = ap.parse_args()
    broot = os.path.join(ROOT, "rewrite", "out", a.baseline); vroot = os.path.join(ROOT, "rewrite", "out", a.variant)
    rows = []; forms = Counter(); form_builds = defaultdict(set)
    for lib in LIBS:
        mb, mv = manifest(broot, lib), manifest(vroot, lib)
        if mb is None or mv is None: print(f"missing manifest for {lib}", file=sys.stderr); continue
        mc = pl.read_csv(os.path.join(ROOT, "corpus", "builds", f"{lib}.tsv"), separator="\t", infer_schema_length=0)
        mv_idx = {(r["prog"], r["opt"]): r for r in mv.iter_rows(named=True)}
        mc_idx = {(r["prog"], r["opt"]): r for r in mc.iter_rows(named=True)}
        for rb in mb.iter_rows(named=True):
            key = (rb["prog"], rb["opt"]); rv = mv_idx.get(key); rc = mc_idx.get(key)
            if rv is None: continue
            belf = os.path.join(broot, rb["elf"]) if rb["elf"] else None; velf = os.path.join(vroot, rv["elf"]) if rv["elf"] else None
            bso = read(os.path.join(broot, rb["counts"] + ".stdout") if rb["counts"] else None)
            # A baseline run whose outputs were cleaned (only count tables kept) falls back to the committed
            # corpus run, which the baseline reproduces exactly (week 5, step 4): stdout and ELF.
            if bso is None and rc and rc["counts"]: bso = read(os.path.join(ROOT, rc["counts"] + ".stdout"))
            if (belf is None or not os.path.exists(belf)) and rc and rc["elf"]: belf = os.path.join(ROOT, rc["elf"])
            vso = read(os.path.join(vroot, rv["counts"] + ".stdout") if rv["counts"] else None)
            raw_same = bso is not None and bso == vso
            mask = lambda b: TIMING_DERIVED.sub(b"", TIMING.sub(b"", b))
            masked_same = bso is not None and vso is not None and mask(bso) == mask(vso)
            ok = rv["spike_exit"] == "0" and (raw_same or (lib == "coremark" and masked_same))
            ib, iv = int(rb["user_insns"] or 0), int(rv["user_insns"] or 0)
            s = sites(velf) if velf else Counter()
            for k, n in s.items(): forms[k] += n; form_builds[k].add((lib,) + key)
            cpc = os.path.join(ROOT, rc["counts"] + ".pc.tsv") if rc and rc["counts"] else None
            bpc = os.path.join(broot, rb["counts"] + ".pc.tsv") if rb["counts"] else None
            rows.append(dict(lib=lib, prog=key[0], opt=key[1], exit_base=rb["spike_exit"], exit_var=rv["spike_exit"],
                             stdout_identical=raw_same, stdout_identical_masked=masked_same, verified=ok,
                             elf_identical=(rb["elf_sha256"] == rv["elf_sha256"] and bool(rb["elf_sha256"])),
                             insns_base=ib, insns_var=iv, insns_saved=(ib - iv) if ok else None, saved_pct=round(100.0 * (ib - iv) / ib, 4) if ok and ib else None,
                             text_base=int(rb["text_bytes"] or 0), text_var=int(rv["text_bytes"] or 0) if rv["text_bytes"] else None,
                             app_text_base=apptext(belf, lib, key[0], key[1]) if belf else None, app_text_var=apptext(velf, lib, key[0], key[1]) if velf else None,
                             sites_a1=sum(n for (p, f), n in s.items() if p == "a1"), sites_a2=sum(n for (p, f), n in s.items() if p == "a2"),
                             shadd_in_elf=shadd_count(velf) if velf else None,
                             corpus_insns_match=(rc is not None and int(rc["user_insns"] or 0) == ib),
                             corpus_pc_match=(cpc is not None and bpc is not None and os.path.exists(cpc) and read(cpc) == read(bpc)),
                             corpus_text_match=(rc is not None and int(rc["text_bytes"] or 0) == int(rb["text_bytes"] or 0)),
                             corpus_elf_match=(rc is not None and rc["elf_sha256"] == rb["elf_sha256"])))
    df = pl.DataFrame(rows)
    out = os.path.join(ROOT, "rewrite", "out", f"compare_{a.variant}.tsv"); df.write_csv(out, separator="\t")
    n = df.height
    print(f"{a.variant} vs {a.baseline}: {n} builds")
    print(f"  verified (exit 0, stdout identical; CoreMark timing lines masked): {int(df['verified'].sum())}/{n};  raw stdout identical {int(df['stdout_identical'].sum())}/{n};  ELF identical {int(df['elf_identical'].sum())}/{n}")
    bad = df.filter(~pl.col("verified"))
    if bad.height: print("  FAILURES:\n" + bad.select("lib", "prog", "opt", "exit_var", "stdout_identical", "stdout_identical_masked").to_pandas().to_string(index=False))
    print(f"  baseline reproduces corpus: insns {int(df['corpus_insns_match'].sum())}/{n}, pc tables {int(df['corpus_pc_match'].sum())}/{n}, text bytes {int(df['corpus_text_match'].sum())}/{n}, elf hash {int(df['corpus_elf_match'].sum())}/{n}")
    sv = df.filter(pl.col("saved_pct").is_not_null())
    if sv.height:
        print(f"  dynamic instructions saved: mean {sv['saved_pct'].mean():.3f}% over {sv.height} verified builds (min {sv['saved_pct'].min():.3f}, max {sv['saved_pct'].max():.3f}); "
              f"suite-wide {100.0 * sv['insns_saved'].sum() / sv['insns_base'].sum():.3f}%")
        tb = sv.filter(pl.col("text_var").is_not_null()).with_columns(((pl.col("text_base") - pl.col("text_var")) * 100.0 / pl.col("text_base")).alias("text_pct"))
        print(f"  static .text bytes saved: mean {tb['text_pct'].mean():.3f}% of the ELF .text")
        ab = sv.filter(pl.col("app_text_base").is_not_null() & pl.col("app_text_var").is_not_null() & (pl.col("app_text_base") > 0))
        if ab.height:
            ab = ab.with_columns(((pl.col("app_text_base") - pl.col("app_text_var")) * 100.0 / pl.col("app_text_base")).alias("app_pct"))
            print(f"  app-only bytes saved (linked bytes of the program's own functions): mean {ab['app_pct'].mean():.3f}% over {ab.height} builds; "
                  f"suite-wide {100.0 * (ab['app_text_base'].sum() - ab['app_text_var'].sum()) / ab['app_text_base'].sum():.3f}%")
    print(f"  sites: a1 {int(df['sites_a1'].sum())}, a2 {int(df['sites_a2'].sum())}; sh{{1,2,3}}add in variant ELFs: {int(df['shadd_in_elf'].fill_null(0).sum())}")
    for (p, f), c in sorted(forms.items(), key=lambda kv: -kv[1]): print(f"    {p}  {f:40s} {c:6d} sites in {len(form_builds[(p, f)])} builds")
    print(f"  per-build table: {out}")
    print("\n" + df.select("lib", "prog", "opt", "verified", "elf_identical", "insns_base", "insns_saved", "saved_pct", "text_base", "text_var", "sites_a1", "sites_a2", "shadd_in_elf").to_pandas().to_string(index=False))

if __name__ == "__main__":
    main()
