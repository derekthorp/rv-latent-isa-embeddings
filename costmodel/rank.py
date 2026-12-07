#!/usr/bin/env python3
"""Week 7: rank the candidates per core and say how stable the differences are (research question 3, F28).

Reads costmodel/out/per_build.tsv (costmodel/model.py). For each core a candidate's score is its mean % of
cycles saved over the Embench builds. Reported:
  - the score table and each candidate's rank per core (among the candidates every core can score)
  - rank changes against the 2-stage Ibex, and Spearman's rank correlation between cores
  - a bootstrap over builds (2000 resamples of the 38 builds, the same resample for every core): how often each
    candidate lands in a core's top 3, and a 90% interval for each correlation. Most candidates weigh almost
    nothing, so ranks in the tail are noise; the bootstrap says which changes are not.
-> costmodel/out/scores.tsv, ranks.tsv
"""
import csv
import os
import random
import statistics as st
from collections import defaultdict

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
SHORT = {"A1 shift-add k1-3 (built)": "A1 shift-add", "A2 add;lw/lbu 0 (built)": "A2 indexed load",
         "scaled indexed load slli;add;lw/lbu 0": "A4 scaled indexed load", "indexed load, other widths add;lh/lhu/lb 0": "indexed lh/lhu/lb",
         "indexed load with offset add;l* off!=0": "indexed load + offset", "wide shift-add k4-31": "shift-add, shift 4-31",
         "zext.h slli16;srli16": "zext.h", "sext.h slli16;srai16": "sext.h", "sext.b slli24;srai24": "sext.b",
         "andn/orn xori-1;and/or": "andn/orn/xnor", "lui;addi (32-bit constant)": "lui;addi", "auipc;addi (pc-relative address)": "auipc;addi",
         "lui;load/store (absolute address)": "lui;load/store", "load-op lw;add/xor/or/and/sub": "load-op",
         "post-increment load l*;addi base": "post-increment load", "mv;mv": "mv;mv",
         "store with post-increment s*;addi base": "post-increment store"}


def spearman(a, b):
    n = len(a)
    if n < 3: return float("nan")
    ra = {k: r for r, k in enumerate(sorted(range(n), key=lambda i: -a[i]))}
    rb = {k: r for r, k in enumerate(sorted(range(n), key=lambda i: -b[i]))}
    d = sum((ra[i] - rb[i]) ** 2 for i in range(n))
    return 1 - 6 * d / (n * (n * n - 1))


def main():
    data = defaultdict(dict)        # (core, candidate) -> {build: pct}
    for r in csv.DictReader(open(f"{OUT}/per_build.tsv"), delimiter="\t"):
        data[(r["core"], r["candidate"])][(r["opt"], r["prog"])] = float(r["pct_cycles"])
    cores = [c for c in ("ibex2", "ibex3", "rocket", "p470", "nanhu") if any(k[0] == c for k in data)]
    cands = sorted({k[1] for k in data}, key=lambda c: -st.mean(data[(cores[0], c)].values()))
    builds = sorted(data[(cores[0], cands[0])])
    common = [c for c in cands if all((core, c) in data for core in cores)]
    score = {(core, c): st.mean(data[(core, c)][b] for b in builds) for core in cores for c in cands if (core, c) in data}
    rank = {core: {c: r + 1 for r, c in enumerate(sorted(common, key=lambda c: -score[(core, c)]))} for core in cores}

    print(f"{len(builds)} builds, {len(cands)} candidates ({len(common)} scored on every core)\n")
    print(f"{'candidate':24s} " + " ".join(f"{c:>13s}" for c in cores) + "   (% of cycles saved, rank among the common candidates)")
    with open(f"{OUT}/scores.tsv", "w") as f:
        f.write("candidate\t" + "\t".join(f"{c}_pct\t{c}_rank" for c in cores) + "\n")
        for c in cands:
            cells = []; row = [SHORT.get(c, c)]
            for core in cores:
                if (core, c) in score:
                    r = rank[core].get(c)
                    cells.append(f"{score[(core, c)]:7.3f} {'#' + str(r) if r else '':>4s}"); row += [f"{score[(core, c)]:.4f}", str(r or "")]
                else: cells.append(f"{'-':>12s}"); row += ["", ""]
            print(f"{SHORT.get(c, c):24s} " + "  ".join(cells))
            f.write("\t".join(row) + "\n")

    # bootstrap over builds
    random.seed(548); B = 2000
    top3 = {core: defaultdict(int) for core in cores}; rho = defaultdict(list); first = {core: defaultdict(int) for core in cores}
    for _ in range(B):
        sample = [random.choice(builds) for _ in builds]
        sc = {core: [st.fmean(data[(core, c)][b] for b in sample) for c in common] for core in cores}
        for core in cores:
            order = sorted(range(len(common)), key=lambda i: -sc[core][i])
            first[core][common[order[0]]] += 1
            for i in order[:3]: top3[core][common[i]] += 1
        for core in cores[1:]: rho[core].append(spearman(sc[cores[0]], sc[core]))
    print(f"\nbootstrap over builds ({B} resamples): share of resamples in which a candidate is in the core's top 3 (and first)")
    print(f"{'candidate':24s} " + " ".join(f"{c:>13s}" for c in cores))
    with open(f"{OUT}/ranks.tsv", "w") as f:
        f.write("candidate\t" + "\t".join(f"{c}_top3\t{c}_first" for c in cores) + "\n")
        for c in common:
            if not any(top3[core][c] for core in cores): continue
            print(f"{SHORT.get(c, c):24s} " + " ".join(f"{100 * top3[core][c] / B:6.0f}% ({100 * first[core][c] / B:3.0f}%)" for core in cores))
            f.write(SHORT.get(c, c) + "\t" + "\t".join(f"{top3[core][c] / B:.3f}\t{first[core][c] / B:.3f}" for core in cores) + "\n")
    print(f"\nrank correlation with {cores[0]} over the {len(common)} common candidates (Spearman; bootstrap median and 90% interval)")
    for core in cores[1:]:
        v = sorted(rho[core]); point = spearman([score[(cores[0], c)] for c in common], [score[(core, c)] for c in common])
        print(f"  {core:7s} {point:+.2f}   median {v[len(v) // 2]:+.2f}  [{v[int(0.05 * len(v))]:+.2f}, {v[int(0.95 * len(v))]:+.2f}]")
    print(f"\n-> {os.path.relpath(OUT)}/scores.tsv, ranks.tsv")


if __name__ == "__main__":
    main()
