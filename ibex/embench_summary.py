#!/usr/bin/env python3
"""Summarise the week-6 Embench-IoT runs on Ibex (ibex/results/embench/*.tsv from ibex/run-embench.sh).

    python3 ibex/embench_summary.py            -> ibex/results/embench/summary.tsv and a printed table

Rows are the 38 held-out Embench builds (19 programs x Os/O2), timed region = benchmark() only.
Routes, each against base-x0 (unmodified binary on the patched RTL with everything off):
  newinsn   a1a2-x3   rewritten binary (sh{k}add, lw.idx, lbu.idx) on Ibex with Zba + indexed loads
  fusion    base-x4   unmodified binary on Ibex with decoder fusion only
  zbagcc    zba-gcc-x3  GCC's own -march=rv32imc_zba code generation
  zbaa2     zba-a2-x3   GCC's Zba code generation, then the rewriter's add;l{w,bu} -> l{w,bu}.idx
The route table (second) adds the Zcmp routes and the scaled indexed loads (A4): a1a2a4 (rewriter: chains
slli;add;l* -> l*.idx.s{k}) and zba-a2a4 (GCC Zba, then sh{k}add;l* -> l*.idx.s{k} and the A2 loads).
Columns per route: cycle saving %, retirement (minstret) saving %. For the new-instruction route the
retirement saving is the number of executed rewritten sites; fusion coverage is fused pairs (hpm13) over
those sites, i.e. how many of the dynamic pairs the rewriter removes the fetch-limited detector catches.
A second table compares every route, with the cycle saving also given net of the change in fetch-wait
cycles (mhpmcounter4): code that moves shifts loop alignment and the 32-bit fetch port's stalls, which is
noise for a route that changes few instructions (Zcmp). The Zcmp routes run on the patched core with Ibex's
own Zcb/Zcmp (IBEX_ZC=ZcaZcbZcmp, XRVLAT=3); base on that model must equal base-x3 cycle for cycle.
Also checks that base-xorig (unmodified Ibex), base-x0 and base-x3 agree cycle for cycle.
"""
import csv
import statistics as st
from pathlib import Path

RES = Path(__file__).resolve().parent / "results" / "embench"


def load(name):
    with open(RES / f"{name}.tsv") as f:
        return {(r["opt"], r["prog"]): r for r in csv.DictReader(f, delimiter="\t")}


def main():
    orig, b0, b3, b4, n3, z3, za = (load(n) for n in
                                    ["base-xorig", "base-x0", "base-x3", "base-x4", "a1a2-x3", "zba-gcc-x3",
                                     "zba-a2-x3"])
    keys = sorted(b0, key=lambda k: (k[1], k[0] != "Os"))
    same = [k for k in keys if orig[k]["mcycle"] == b0[k]["mcycle"] == b3[k]["mcycle"]
            and orig[k]["minstret"] == b0[k]["minstret"] == b3[k]["minstret"]]
    rows = []
    for k in keys:
        c0, i0 = int(b0[k]["mcycle"]), int(b0[k]["minstret"])
        cn, inn = int(n3[k]["mcycle"]), int(n3[k]["minstret"])
        cf, if_, fused = int(b4[k]["mcycle"]), int(b4[k]["minstret"]), int(b4[k]["hpm13"])
        cz, iz = int(z3[k]["mcycle"]), int(z3[k]["minstret"])
        ca, ia = int(za[k]["mcycle"]), int(za[k]["minstret"])
        sites = i0 - inn
        rows.append(dict(
            opt=k[0], prog=k[1], cycles=c0, instret=i0,
            newinsn_cyc=100 * (c0 - cn) / c0, newinsn_ret=100 * sites / i0,
            fusion_cyc=100 * (c0 - cf) / c0, fusion_ret=100 * (i0 - if_) / i0,
            fused=fused, sites=sites, coverage=(100 * fused / sites) if sites else float("nan"),
            cyc_per_site_new=(c0 - cn) / sites if sites else float("nan"),
            cyc_per_fused=(c0 - cf) / fused if fused else float("nan"),
            zbagcc_cyc=100 * (c0 - cz) / c0, zbagcc_ret=100 * (i0 - iz) / i0,
            zbaa2_cyc=100 * (c0 - ca) / c0, zbaa2_ret=100 * (i0 - ia) / i0))
    cols = list(rows[0])
    with open(RES / "summary.tsv", "w") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(f"{r[c]:.3f}" if isinstance(r[c], float) else str(r[c]) for c in cols) + "\n")

    print(f"unmodified binaries: base on unmodified Ibex = patched x0 = patched x3, cycle and instret exact: "
          f"{len(same)}/{len(keys)}")
    print(f"{'build':22s} {'new cyc%':>8s} {'new ret%':>8s} {'fus cyc%':>8s} {'fus ret%':>8s} "
          f"{'cover%':>7s} {'zba cyc%':>8s} {'z+a2 cy%':>8s}")
    for r in rows:
        print(f"{r['prog'] + ' ' + r['opt']:22s} {r['newinsn_cyc']:8.2f} {r['newinsn_ret']:8.2f} "
              f"{r['fusion_cyc']:8.2f} {r['fusion_ret']:8.2f} {r['coverage']:7.1f} {r['zbagcc_cyc']:8.2f} {r['zbaa2_cyc']:8.2f}")
    m = lambda c: st.mean(r[c] for r in rows)
    tot = lambda a, b: 100 * sum(r[a] for r in rows) / sum(r[b] for r in rows)
    S = sum(r["sites"] for r in rows); F = sum(r["fused"] for r in rows)
    C0 = sum(r["cycles"] for r in rows)
    print(f"{'mean (38 builds)':22s} {m('newinsn_cyc'):8.2f} {m('newinsn_ret'):8.2f} {m('fusion_cyc'):8.2f} "
          f"{m('fusion_ret'):8.2f} {'':7s} {m('zbagcc_cyc'):8.2f} {m('zbaa2_cyc'):8.2f}")
    sn = sum(r["cycles"] * r["newinsn_cyc"] for r in rows) / C0
    sf = sum(r["cycles"] * r["fusion_cyc"] for r in rows) / C0
    sz = sum(r["cycles"] * r["zbagcc_cyc"] for r in rows) / C0
    sa = sum(r["cycles"] * r["zbaa2_cyc"] for r in rows) / C0
    print(f"suite-wide cycles: new-instruction {sn:.2f}%, fusion {sf:.2f}%, zba-gcc {sz:.2f}%, zba+a2 {sa:.2f}%")
    print(f"executed rewritten sites {S:,}; fused pairs {F:,}; fusion coverage {100 * F / S:.1f}%")
    cn = sum(r["cycles"] * r["newinsn_cyc"] / 100 for r in rows); cf = sum(r["cycles"] * r["fusion_cyc"] / 100 for r in rows)
    print(f"cycles saved per executed site: new-instruction {cn / S:.3f}; per fused pair: fusion {cf / F:.3f}")
    print(f"zba+a2 over zba-gcc: mean {m('zbaa2_cyc') - m('zbagcc_cyc'):.2f} pts; retirements zba-gcc "
          f"{m('zbagcc_ret'):.2f}%, zba+a2 {m('zbaa2_ret'):.2f}%")
    print(f"zba+a2 per-build cycle range {min(r['zbaa2_cyc'] for r in rows):.2f}% .. {max(r['zbaa2_cyc'] for r in rows):.2f}%")
    print(f"zba-gcc per-build cycle range {min(r['zbagcc_cyc'] for r in rows):.2f}% .. {max(r['zbagcc_cyc'] for r in rows):.2f}%")

    routes(b0, keys)


ROUTES = [("rewriter a1a2", "a1a2-x3"), ("fusion", "base-x4"), ("zba-gcc", "zba-gcc-x3"), ("zba-a2", "zba-a2-x3"),
          ("zcmp", "zcmp-x3-ZcaZcbZcmp"), ("zcb-zcmp", "zcb-zcmp-x3-ZcaZcbZcmp"),
          ("zcmp-zba-a2", "zcmp-zba-a2-x3-ZcaZcbZcmp"), ("a1a2a4", "a1a2a4-x3"), ("zba-a2a4", "zba-a2a4-x3")]


def routes(b0, keys):
    bz = load("base-x3-ZcaZcbZcmp"); b3 = load("base-x3")
    print(f"\nbase on the Zcmp model = base-x3, cycle and instret exact: "
          f"{sum(bz[k]['mcycle'] == b3[k]['mcycle'] and bz[k]['minstret'] == b3[k]['minstret'] for k in keys)}/{len(keys)}")
    print(f"{'route':14s} {'cyc%':>6s} {'net of fetch-wait':>18s} {'ret%':>6s} {'Os cyc%':>8s} {'O2 cyc%':>8s}  range")
    for name, f in ROUTES:
        d = load(f); cyc = []; net = []; ret = []; by = {"Os": [], "O2": []}
        for k in keys:
            c0, i0 = int(b0[k]["mcycle"]), int(b0[k]["minstret"])
            dc = c0 - int(d[k]["mcycle"]); dfw = int(b0[k]["hpm4"]) - int(d[k]["hpm4"])
            cyc.append(100 * dc / c0); net.append(100 * (dc - dfw) / c0); by[k[0]].append(cyc[-1])
            ret.append(100 * (i0 - int(d[k]["minstret"])) / i0)
        print(f"{name:14s} {st.mean(cyc):6.2f} {st.mean(net):18.2f} {st.mean(ret):6.2f} {st.mean(by['Os']):8.2f} "
              f"{st.mean(by['O2']):8.2f}  {min(cyc):.2f}..{max(cyc):.2f}")


if __name__ == "__main__":
    main()
