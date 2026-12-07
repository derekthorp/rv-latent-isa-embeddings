#!/usr/bin/env python3
"""Week 7: per-site cycle savings on Ibex across code layouts (F26).

Collects ibex/results/embench/sites_*.tsv (ibex/site_profile.py, one per route and layout seed, written by
ibex/run-sites.sh) and the counter tables, and reports, with the spread over layouts:

  1. per route and family: executed sites, cycles saved per executed site (site + wake), % of the reference
     program's cycles (mean over the 38 Embench builds)
  2. the drift terms: cycles that moved in instructions the rewrite did not touch (code layout)
  3. the total saving of each route, layout by layout and layout-averaged (mean cycles over the layouts of the
     reference against mean cycles over the layouts of the variant), including the compiler route
     base -> zba-gcc, which is a different compile and has no per-site split
  4. the layout band of a single binary: how far one program's cycle count moves when only its layout changes

usage: site_summary.py [TAG]      TAG: the XTAG of a compiler-experiment run (e.g. nosched); default none
-> ibex/results/embench/site_summary[+TAG].tsv
"""
import csv
import glob
import os
import re
import statistics as st
import sys
from collections import defaultdict

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results", "embench")
tag = "+" + sys.argv[1] if len(sys.argv) > 1 else ""
ROUTES = [("new instructions (rewriter a1,a2,a4 on x3)", f"base{tag}", "0", f"a1a2a4{tag}", "3"),
          ("decoder fusion (unchanged binary on x4)", f"base{tag}", "0", f"base{tag}", "4"),
          ("indexed loads on top of GCC Zba (x3)", f"zba-gcc{tag}", "3", f"zba-a2a4{tag}", "3")]


def rows(path):
    with open(path) as f:
        return list(csv.DictReader(f, delimiter="\t"))


def counters(variant, x):
    """-> {seed: {(opt, prog): (mcycle, minstret, hpm4)}}"""
    out = {}
    for p in glob.glob(f"{RES}/{glob.escape(variant)}-L*-x{x}.tsv"):
        seed = re.search(r"-L(\d+)-x", p).group(1)
        out[seed] = {(r["opt"], r["prog"]): (int(r["mcycle"]), int(r["minstret"]), int(r["hpm4"])) for r in rows(p) if r["rc"] == "0"}
    return out


def rng(v):
    return f"{st.mean(v):.3f} ({min(v):.3f} .. {max(v):.3f})" if v else "-"


def main():
    out = [("route", "family", "layouts", "executions", "fused", "cyc_per_site_mean", "cyc_per_site_min", "cyc_per_site_max",
            "pct_cycles_mean", "pct_cycles_min", "pct_cycles_max")]
    for title, rv, rx, vv, vx in ROUTES:
        fusion = rv == vv
        per = defaultdict(lambda: defaultdict(lambda: dict(ex=0, fz=0, cyc=0, pct=[])))   # family -> seed -> totals
        drift = defaultdict(lambda: defaultdict(list)); builds = {}
        bt = defaultdict(lambda: defaultdict(lambda: dict(c=0, r=0, e=0, cb=0, rb=0, eb=0)))
        for p in sorted(glob.glob(f"{RES}/sites_{glob.escape(rv)}-L*-x{rx}_{glob.escape(vv)}-L*-x{vx}.tsv")):
            seed = re.search(r"-L(\d+)-x", p).group(1); seen = set()
            for r in rows(p):
                b = (r["opt"], r["prog"]); ref = int(r["ref_cycles"])
                if b not in seen:
                    seen.add(b)
                    for k in ("near", "far", "unaligned"): drift[k][seed].append(100 * int(r[k]) / ref)
                if r["family"] == "-": continue
                if "ret_saved_bt" in r:
                    q = bt[r["family"]][seed]
                    q["c"] += int(r["cyc_site"]); q["r"] += int(r["ret_saved"]); q["e"] += int(r["executions"])
                    q["cb"] += int(r["cyc_site_bt"]); q["rb"] += int(r["ret_saved_bt"]); q["eb"] += int(r["executions_bt"])
                t = per[r["family"]][seed]; c = int(r["cyc_site"]) + int(r["cyc_wake"])
                t["ex"] += int(r["executions"]); t["fz"] += int(r["fused"]); t["cyc"] += c; t["pct"].append(100 * c / ref)
            builds[seed] = len(seen)
        if not builds: continue
        seeds = sorted(builds); n = builds[seeds[0]]
        print(f"\n== {title}: {len(seeds)} layouts x {n} builds")
        print(f"{'family':11s} {'executions':>11s} {'fused':>10s}  {'cycles saved per site: mean (min .. max)':42s} {'% of cycles, mean over builds':30s}")
        for fam in sorted(per):
            cps = []; pct = []
            for s in seeds:
                t = per[fam][s]; den = t["fz"] if fusion else t["ex"]
                if den: cps.append(t["cyc"] / den)
                pct.append(sum(t["pct"]) / n)
            t0 = per[fam][seeds[0]]
            print(f"{fam:11s} {t0['ex']:11d} {t0['fz']:10d}  {rng(cps):42s} {rng(pct):30s}")
            out.append((title, fam, len(seeds), t0["ex"], t0["fz"], f"{st.mean(cps):.4f}" if cps else "", f"{min(cps):.4f}" if cps else "",
                        f"{max(cps):.4f}" if cps else "", f"{st.mean(pct):.4f}", f"{min(pct):.4f}", f"{max(pct):.4f}"))
        print("cycles per instruction removed, mean over layouts (range): sites not at a branch target | sites at one (share of executions)")
        for fam in sorted(bt):
            nt = [(bt[fam][s]["c"] - bt[fam][s]["cb"]) / (bt[fam][s]["r"] - bt[fam][s]["rb"]) for s in seeds if bt[fam][s]["r"] - bt[fam][s]["rb"]]
            tg = [bt[fam][s]["cb"] / bt[fam][s]["rb"] for s in seeds if bt[fam][s]["rb"]]
            sh = [100 * bt[fam][s]["eb"] / bt[fam][s]["e"] for s in seeds if bt[fam][s]["e"]]
            print(f"{fam:11s} {rng(nt):28s} | {rng(tg):28s} ({st.mean(sh):.0f}%)" if nt and tg else f"{fam:11s} -")
            out.append((title, fam + " per instruction removed, not at branch target", len(seeds), "", "", f"{st.mean(nt):.4f}" if nt else "", f"{min(nt):.4f}" if nt else "", f"{max(nt):.4f}" if nt else "", "", "", ""))
            out.append((title, fam + " per instruction removed, at branch target", len(seeds), "", "", f"{st.mean(tg):.4f}" if tg else "", f"{min(tg):.4f}" if tg else "", f"{max(tg):.4f}" if tg else "", f"{st.mean(sh):.2f}" if sh else "", "", ""))
        allsites = [sum(sum(per[f][s]["pct"]) for f in per) / n for s in seeds]
        print(f"{'all sites':11s} {'':22s}  {'':42s} {rng(allsites):30s}")
        out.append((title, "all sites", len(seeds), "", "", "", "", "", f"{st.mean(allsites):.4f}", f"{min(allsites):.4f}", f"{max(allsites):.4f}"))
        for k in ("near", "far", "unaligned"):
            means = [st.mean(drift[k][s]) for s in seeds]; every = [x for s in seeds for x in drift[k][s]]
            print(f"drift {k:9s}: mean over builds {rng(means)} %; single build {min(every):+.2f} .. {max(every):+.2f} %")
            out.append((title, "drift " + k, len(seeds), "", "", "", "", "", f"{st.mean(means):.4f}", f"{min(every):.4f}", f"{max(every):.4f}"))

    # totals: layout by layout and layout-averaged, raw and net of fetch waits (hpm4)
    print("\n== total cycles saved, % of the reference (mean over builds)")
    print(f"{'route':44s} {'per layout: mean (min .. max)':32s} {'layout-averaged':>15s} {'net of fetch waits':>18s} {'retirements':>11s}")
    base = counters(f"base{tag}", "0")
    SHARED = {"nsichneu", "statemate"}      # also in the training corpus by source (TACLeBench petrinet, statemate; F10)
    totals = ROUTES + [("GCC Zba alone (recompiled, x3)", f"base{tag}", "0", f"zba-gcc{tag}", "3"),
                       ("GCC Zba + indexed loads (x3)", f"base{tag}", "0", f"zba-a2a4{tag}", "3")]
    if tag:   # a compiler-experiment run: the same binaries against the ORDINARY base on the unmodified core
        totals += [(f"vs ordinary base: plain compiler{tag} (x0)", "base", "0", f"base{tag}", "0"),
                   (f"vs ordinary base: fusion{tag} (x4)", "base", "0", f"base{tag}", "4"),
                   (f"vs ordinary base: rewriter{tag} (x3)", "base", "0", f"a1a2a4{tag}", "3"),
                   (f"vs ordinary base: GCC Zba + indexed loads{tag} (x3)", "base", "0", f"zba-a2a4{tag}", "3")]
    totals += [(t + ", without nsichneu and statemate", a, b, c, d) for t, a, b, c, d in totals[:1] + totals[1:2] + totals[4:5] + totals[5:]]
    for title, rv, rx, vv, vx in totals:
        R, V = counters(rv, rx), counters(vv, vx)
        seeds = sorted(set(R) & set(V))
        if not seeds: continue
        keys = sorted(set.intersection(*[set(R[s]) & set(V[s]) for s in seeds]))
        if title.endswith("statemate"): keys = [k for k in keys if k[1] not in SHARED]
        per_layout = [st.mean(100 * (R[s][k][0] - V[s][k][0]) / R[s][k][0] for k in keys) for s in seeds]
        avg = []; net = []; ret = []
        for k in keys:
            r = st.mean(R[s][k][0] for s in seeds); v = st.mean(V[s][k][0] for s in seeds)
            rn = st.mean(R[s][k][0] - R[s][k][2] for s in seeds); vn = st.mean(V[s][k][0] - V[s][k][2] for s in seeds)
            avg.append(100 * (r - v) / r); net.append(100 * (rn - vn) / r)
            ret.append(100 * (R[seeds[0]][k][1] - V[seeds[0]][k][1]) / R[seeds[0]][k][1])
        print(f"{title[:74]:74s} {rng(per_layout):32s} {st.mean(avg):15.3f} {st.mean(net):18.3f} {st.mean(ret):11.3f}")
        out.append((title, "total", len(seeds), "", "", "", "", "", f"{st.mean(avg):.4f}", f"{min(per_layout):.4f}", f"{max(per_layout):.4f}"))

    # layout band of one binary
    if len(base) > 1:
        seeds = sorted(base); keys = sorted(set.intersection(*[set(base[s]) for s in seeds]))
        band = [100 * (max(base[s][k][0] for s in seeds) - min(base[s][k][0] for s in seeds)) / st.mean(base[s][k][0] for s in seeds) for k in keys]
        worst = max(zip(band, keys))
        print(f"\n== layout band of the unmodified program on unmodified hardware ({len(seeds)} layouts): cycles move by "
              f"{st.mean(band):.2f}% on average, median {st.median(band):.2f}%, up to {worst[0]:.2f}% ({worst[1][1]} -{worst[1][0]})")
        out.append(("layout band, base on x0", "max-min over layouts", len(seeds), "", "", "", "", "", f"{st.mean(band):.4f}", f"{min(band):.4f}", f"{max(band):.4f}"))
    path = f"{RES}/site_summary{tag}.tsv"
    with open(path, "w") as f:
        for r in out: f.write("\t".join(str(x) for x in r) + "\n")
    print(f"\n-> {os.path.relpath(path)}")


if __name__ == "__main__":
    main()
