#!/usr/bin/env python3
"""Week 7: area and timing of the Track A hardware from the synthesis matrix (synth/all.sh), F27.

Reads synth/out/<config>@<target>/summary.tsv (flat runs at several ABC delay targets) and
synth/out/<config>@hier/area.rpt (hierarchy kept), and reports

  1. area per configuration in gate equivalents (NAND2_X1 = 0.798 um^2) and its difference from x0 (the patched
     core with every extension off) at the same ABC target: mean and range over the targets
  2. the noise band: the same differences for `orig` and `a2x0`, which are the same logic as x0. A difference
     inside that band is not a result.
  3. timing at the reporting clock: worst slack of the register-to-register and input-to-register groups and of
     the instruction bus to any register (the path fusion lengthens), the latter for each input budget; the
     best over the ABC targets, and the shortest period that would meet reg2reg (clock minus slack)
  4. where the area sits: per-module areas from the hierarchical runs, x1..x7 against x0

-> synth/results/summary.tsv (every run), synth/results/area.tsv, synth/results/modules.tsv
"""
import csv
import glob
import os
import re
import statistics as st
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = f"{HERE}/out"; RES = f"{HERE}/results"
GE = 0.798
ORDER = ["orig", "x0", "a2x0", "x1", "a2x2", "x2", "x3", "x4", "x7", "b1", "b2", "zc3", "wb-x0", "wb-x3"]
WHAT = {"orig": "unmodified Ibex, config small", "x0": "patched, all off (reference)", "a2x0": "pre-A4 patch, all off",
        "x1": "A1: Zba sh{1,2,3}add", "a2x2": "A2: lw.idx, lbu.idx", "x2": "A2 + A4: all widths, scaled",
        "x3": "new-instruction route (A1+A2+A4)", "x4": "decoder fusion (A1, A2)", "x7": "both routes",
        "b1": "scale: RV32B balanced", "b2": "scale: RV32B full", "zc3": "scale: Zcb + Zcmp",
        "wb-x0": "3-stage (writeback), all off", "wb-x3": "3-stage, new instructions"}


def fnum(s):
    try: return float(s)
    except (TypeError, ValueError): return None


def modules(path):
    """Hierarchical stat report -> {base module name: area including its submodules, all instances}."""
    local, subs, cur, in_sub = {}, defaultdict(dict), None, False
    for line in open(path):
        m = re.match(r"^=== (.*) ===$", line.strip())
        if m:
            cur = m.group(1) if m.group(1) != "design hierarchy" else None; in_sub = False; continue
        if cur is None: continue
        p = line.split()
        if len(p) == 3 and p[2] == "submodules": in_sub = True
        elif in_sub and len(p) == 3 and p[1] == "-": subs[cur][p[2]] = int(p[0])
        elif line.strip().startswith("Chip area for module"):
            # the exact figure; the `cells` line above it is rounded to three significant digits (week-7 review)
            local[cur] = float(line.rsplit(":", 1)[1]); in_sub = False
    def base(n):
        m = re.match(r"^\$paramod(?:\$[0-9a-f]+)?\\(\w+)", n)
        return m.group(1) if m else n.lstrip("\\")
    def incl(n): return local.get(n, 0.0) + sum(c * incl(s) for s, c in subs[n].items())
    # instance counts from the top down
    count = defaultdict(int)
    def walk(n, k):
        count[n] += k
        for s, c in subs[n].items(): walk(s, k * c)
    walk("ibex_top", 1)
    own = defaultdict(float)
    for n, k in count.items(): own[base(n)] += k * local.get(n, 0.0)
    return own, incl("ibex_top")


def main():
    os.makedirs(RES, exist_ok=True)
    runs = []
    for p in sorted(glob.glob(f"{OUT}/*@*/summary.tsv")):
        r = next(csv.DictReader(open(p), delimiter="\t"))
        r["config"], r["target"] = r["name"].split("@")
        runs.append(r)
    cols = sorted({k for r in runs for k in r}, key=lambda k: (not k in ("name", "config", "target"), k))
    with open(f"{RES}/summary.tsv", "w") as f:
        w = csv.DictWriter(f, cols, delimiter="\t"); w.writeheader(); w.writerows(runs)
    flat = defaultdict(dict)
    for r in runs:
        if r["target"] != "hier": flat[r["config"]][int(r["target"])] = r
    targets = sorted(flat["x0"])
    print(f"ABC delay targets (ps): {targets}; reporting clock {runs[0]['clk_ps']} ps; 1 GE = {GE} um^2 (NAND2_X1)\n")
    print(f"{'config':7s} {'what':34s} {'area GE (mean)':>14s} {'vs x0: mean':>12s} {'min':>7s} {'max':>7s} {'%':>6s}")
    rows = [("config", "what", "area_ge_mean", "delta_ge_mean", "delta_ge_min", "delta_ge_max", "delta_pct") + tuple(f"area_ge@{t}" for t in targets)]
    band = 0.0
    for c in [c for c in ORDER if c in flat]:
        ref = "wb-x0" if c == "wb-x3" else "x0"
        a = [float(flat[c][t]["area_ge"]) for t in targets if t in flat[c]]
        d = [float(flat[c][t]["area_ge"]) - float(flat[ref][t]["area_ge"]) for t in targets if t in flat[c] and t in flat[ref]]
        pct = 100 * st.mean(d) / st.mean(float(flat[ref][t]["area_ge"]) for t in targets)
        note = "  (vs wb-x0)" if c == "wb-x3" else ""
        print(f"{c:7s} {WHAT.get(c, ''):34s} {st.mean(a):14.0f} {st.mean(d):+12.0f} {min(d):+7.0f} {max(d):+7.0f} {pct:+6.2f}{note}")
        rows.append((c, WHAT.get(c, ""), f"{st.mean(a):.1f}", f"{st.mean(d):.1f}", f"{min(d):.1f}", f"{max(d):.1f}", f"{pct:.3f}") +
                    tuple(flat[c].get(t, {}).get("area_ge", "") for t in targets))
        if c in ("orig", "a2x0"): band = max(band, max(abs(x) for x in d))
    print(f"\nnoise band (same logic, different source text: orig, a2x0 vs x0): up to +/-{band:.0f} GE at one target")
    with open(f"{RES}/area.tsv", "w") as f:
        for r in rows: f.write("\t".join(r) + "\n")

    slack_cols = [k for k in cols if k.startswith("slack_")]
    if any(fnum(r.get("slack_reg2reg")) is not None for r in runs):
        clk = float(runs[0]["clk_ps"]) / 1000
        show = ["slack_reg2reg", "slack_in2reg", "slack_instr2reg"] + [k for k in slack_cols if "instr2reg@" in k]
        print(f"\nworst slack at a {clk:.1f} ns clock, ns: best over the ABC targets (range over the targets)")
        print(f"{'config':7s} " + " ".join(f"{k[6:]:>24s}" for k in show) + f" {'min period reg2reg':>19s}")
        for c in [c for c in ORDER if c in flat]:
            cells = []
            for k in show:
                v = [fnum(flat[c][t].get(k)) for t in targets if t in flat[c]]; v = [x for x in v if x is not None]
                cells.append(f"{max(v):+.3f} ({min(v):+.3f}..{max(v):+.3f})" if v else "-")
            rr = [fnum(flat[c][t].get("slack_reg2reg")) for t in targets if t in flat[c]]; rr = [x for x in rr if x is not None]
            print(f"{c:7s} " + " ".join(f"{x:>24s}" for x in cells) + (f" {clk - max(rr):16.3f} ns" if rr else ""))

    if any(fnum(r.get("minperiod_all")) is not None for r in runs):
        print("\nshortest clock meeting the constraints, ns (bisection in sta.tcl; best over the ABC targets): all four path groups / reg2reg alone")
        ref = None
        for c in [c for c in ORDER if c in flat]:
            a = [fnum(flat[c][t].get("minperiod_all")) for t in targets if t in flat[c]]; a = [x for x in a if x is not None]
            g = [fnum(flat[c][t].get("minperiod_reg2reg")) for t in targets if t in flat[c]]; g = [x for x in g if x is not None]
            if not a: continue
            if c == "x0": ref = min(a)
            rel = f"  ({100 * (min(a) - ref) / ref:+.1f}% vs x0)" if ref and c != "x0" else ""
            print(f"{c:7s} {min(a):7.3f} / {min(g):7.3f}{rel}")
    hier = {r["config"]: f"{OUT}/{r['name']}/area.rpt" for r in runs if r["target"] == "hier"}
    if "x0" in hier:
        own = {c: modules(p) for c, p in hier.items()}
        names = sorted({m for c in own for m in own[c][0]}, key=lambda m: -own["x0"][0].get(m, 0))
        cs = [c for c in ORDER if c in own]
        print("\nper-module area, hierarchy kept (GE, module's own cells, all instances); x0 absolute, others as differences")
        print(f"{'module':24s} " + " ".join(f"{c:>8s}" for c in cs))
        with open(f"{RES}/modules.tsv", "w") as f:
            f.write("module\t" + "\t".join(cs) + "\n")
            for m in names + ["TOTAL"]:
                v = [(own[c][1] if m == "TOTAL" else own[c][0].get(m, 0.0)) / GE for c in cs]
                f.write(m + "\t" + "\t".join(f"{x:.1f}" for x in v) + "\n")
                d = [v[0]] + [x - v[0] for x in v[1:]]
                if m == "TOTAL" or any(abs(x) >= 5 for x in d[1:]):
                    print(f"{m:24s} {d[0]:8.0f} " + " ".join(f"{x:+8.0f}" for x in d[1:]))
    print(f"\n-> {os.path.relpath(RES)}/summary.tsv, area.tsv, modules.tsv")


if __name__ == "__main__":
    main()
