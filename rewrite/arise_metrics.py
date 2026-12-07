#!/usr/bin/env python3
"""Week 7: ARISE's three metrics for what was actually built (final table, F30).

For each rewriter variant (rewrite/build.sh) on the 42 held-out builds: static code size (.text bytes of the ELF,
and of the program's own objects where the wrapper recorded them), dynamic code size (bytes fetched: sum of
instruction length x execution count from the Spike count tables) and dynamic instruction count, each as the
mean over builds of the % saved against the baseline build. Only builds whose rewritten run passed are counted.
-> rewrite/out/arise_metrics.tsv
"""
import csv, os, statistics as st, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = f"{ROOT}/rewrite/out"
VARIANTS = sys.argv[1:] or ["a1", "a2", "a1a2", "a1a2a4", "zba-gcc", "zba-a2", "zba-a2a4", "zcmp", "zcb-zcmp", "zcmp-zba-a2"]

def manifest(variant):
    rows = {}
    for lib in ("embench-iot", "coremark"):
        p = f"{OUT}/{variant}/corpus/builds/{lib}.tsv"
        if not os.path.exists(p): continue
        for r in csv.DictReader(open(p), delimiter="\t"):
            if r["spike_exit"] == "0": rows[(lib, r["prog"], r["opt"])] = r
    return rows

def dyn(variant, r):
    b = c = 0
    with open(f"{OUT}/{variant}/{r['counts']}.pc.tsv") as f:
        for line in f:
            p = line.split("\t"); n = int(p[2]); b += int(p[1]) * n; c += n
    return b, c

def apptext(variant, r):
    p = f"{OUT}/{variant}/{r['elf']}.apptext"
    return int(open(p).read()) if os.path.exists(p) else None

def main():
    base = manifest("baseline")
    null = manifest("null")          # the wrapper with no patterns: the app-only baseline (same objects, unrewritten)
    lines = ["variant\tbuilds\tstatic_text_pct\tstatic_app_pct\tdyn_bytes_pct\tdyn_count_pct"]
    print(f"{'variant':12s} {'builds':>6s} {'static .text':>12s} {'static app':>10s} {'dyn bytes':>9s} {'dyn count':>9s}   (% saved, mean over builds)")
    for v in VARIANTS:
        var = manifest(v); keys = sorted(set(base) & set(var))
        if not keys: continue
        s_text, s_app, d_b, d_c = [], [], [], []
        for k in keys:
            bb, bc = dyn("baseline", base[k]); vb, vc = dyn(v, var[k])
            s_text.append(100 * (int(base[k]["text_bytes"]) - int(var[k]["text_bytes"])) / int(base[k]["text_bytes"]))
            d_b.append(100 * (bb - vb) / bb); d_c.append(100 * (bc - vc) / bc)
            a0 = apptext("null", null[k]) if k in null else None; a1 = apptext(v, var[k])
            if a0 and a1: s_app.append(100 * (a0 - a1) / a0)
        app = f"{st.mean(s_app):.3f}" if s_app else ""
        print(f"{v:12s} {len(keys):6d} {st.mean(s_text):12.3f} {app:>10s} {st.mean(d_b):9.3f} {st.mean(d_c):9.3f}")
        lines.append(f"{v}\t{len(keys)}\t{st.mean(s_text):.4f}\t{app}\t{st.mean(d_b):.4f}\t{st.mean(d_c):.4f}")
    open(f"{OUT}/arise_metrics.tsv", "w").write("\n".join(lines) + "\n")

if __name__ == "__main__":
    main()
