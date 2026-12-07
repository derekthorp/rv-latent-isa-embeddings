#!/usr/bin/env python3
"""Week 7 (F29): table for rewrite/compiler_experiment.sh. For each compiler setting, the Embench-IoT builds
compiled plainly and through the rewriter (a1,a2,a4): instructions executed on Spike and the % the rewriter
removes (mean over programs, and suite-wide). Every rewritten build must exit 0 (its self-check passed).
-> rewrite/out/compiler_experiment.tsv"""
import csv, os, statistics as st
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
ROWS = [("-O0", "+levels", "O0"), ("-O1", "+levels", "O1"), ("-Os", "", "Os"), ("-O2", "", "O2"),
        ("-Os, no scheduling", "+nosched", "Os"), ("-O2, no scheduling", "+nosched", "O2"),
        ("-Os, no ivopts", "+noivopts", "Os"), ("-O2, no ivopts", "+noivopts", "O2"),
        ("-Os, first sched. pass off", "+nosched1", "Os"), ("-O2, first sched. pass off", "+nosched1", "O2"),
        ("-Os, second sched. pass off", "+nosched2", "Os"), ("-O2, second sched. pass off", "+nosched2", "O2")]
for _t in ("size", "sifive-e20", "generic-ooo", "sifive-7-series"):
    ROWS += [(f"-Os -mtune={_t}", f"+tune-{_t}", "Os"), (f"-O2 -mtune={_t}", f"+tune-{_t}", "O2")]
def man(variant, opt):
    p = f"{OUT}/{variant}/corpus/builds/embench-iot.tsv"
    if not os.path.exists(p): return {}
    return {r["prog"]: r for r in csv.DictReader(open(p), delimiter="\t") if r["opt"] == opt}
def sites(variant, opt):
    """Static sites the rewriter took (a1, a2, a4), summed over the programs, from the wrapper's per-ELF tables."""
    import glob
    n = 0
    for p in glob.glob(f"{OUT}/{variant}/corpus/build/embench-iot/{opt}/*.elf.rewrite.tsv"):
        for line in open(p):
            f = line.rstrip("\n").split("\t")
            if len(f) == 4 and f[1] in ("a1", "a2", "a4"): n += int(f[3])
    return n
lines = ["setting\tprograms\tpassed\tbase_insns\tsaved_mean_pct\tsaved_median_pct\tsaved_suite_pct\tmax_pct\tprograms_over_1pct\tstatic_sites"]
print(f"{'GCC setting':28s} {'n':>2s} {'ok':>2s} {'instructions':>12s} {'saved, mean':>11s} {'median':>7s} {'suite':>6s} {'max':>6s} {'>1%':>3s} {'sites':>5s}")
for name, tag, opt in ROWS:
    b = man("baseline" + tag, opt); r = man("a1a2a4" + tag, opt)
    ks = sorted(set(b) & set(r)); ok = [k for k in ks if b[k]["spike_exit"] == "0" and r[k]["spike_exit"] == "0"]
    if not ok: continue
    bi = [int(b[k]["user_insns"]) for k in ok]; ri = [int(r[k]["user_insns"]) for k in ok]
    pct = [100 * (x - y) / x for x, y in zip(bi, ri)]; ns = sites("a1a2a4" + tag, opt)
    print(f"{name:28s} {len(ks):2d} {len(ok):2d} {sum(bi):12d} {st.mean(pct):10.2f}% {st.median(pct):6.2f}% {100 * (sum(bi) - sum(ri)) / sum(bi):5.2f}% {max(pct):5.2f}% {sum(p > 1 for p in pct):3d} {ns:5d}")
    lines.append(f"{name}\t{len(ks)}\t{len(ok)}\t{sum(bi)}\t{st.mean(pct):.3f}\t{st.median(pct):.3f}\t{100 * (sum(bi) - sum(ri)) / sum(bi):.3f}\t{max(pct):.3f}\t{sum(p > 1 for p in pct)}\t{ns}")
open(f"{OUT}/compiler_experiment.tsv", "w").write("\n".join(lines) + "\n")
