#!/usr/bin/env bash
# Week 7: the synthesis matrix (F27). Every configuration is synthesised flat at several ABC delay targets,
# because technology mapping is chaotic: two logically identical inputs differ by tens of gates, and a
# difference inside that band is not a result. The band is measured, not assumed: `orig` (unmodified Ibex),
# `x0` (patched, everything off) and `a2x0` (the pre-A4 patch, everything off) are the same logic.
#   synth/all.sh              all configurations, PAR runs at a time (default 4)
#   TARGETS="2000" synth/all.sh x0 x4
# -> synth/out/<config>@<target>/summary.tsv, collected by synth/summary.py into synth/results/.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/.." && pwd)"
TARGETS="${TARGETS:-2000 3000}"     # ABC returns the same netlist for 1500, 2000 and 2500 (week-7 review); 3000 resizes cells; PAR="${PAR:-4}"
A2="$ROOT/third_party/ibex-xrvlat-a2"
cfg() {  # name -> environment for run.sh
  case "$1" in
    orig)  echo "TREE=orig" ;;
    x[0-7]) echo "TREE=xrvlat XRVLAT=${1#x}" ;;
    a2x0)  echo "TREE=$A2 XRVLAT=0" ;;
    a2x2)  echo "TREE=$A2 XRVLAT=2" ;;                   # indexed loads before A4: lw.idx / lbu.idx only
    b1)    echo "TREE=xrvlat RV32B=1" ;;                 # scale: Ibex's RV32BBalanced (Zba Zbb Zbs + more)
    b2)    echo "TREE=xrvlat RV32B=2" ;;                 # scale: RV32BFull
    zc3)   echo "TREE=xrvlat RV32ZC=3" ;;                # scale: Zcb + Zcmp (F21)
    wb-x0) echo "TREE=xrvlat WB=1 XRVLAT=0" ;;           # the 3-stage core of the cost model
    wb-x3) echo "TREE=xrvlat WB=1 XRVLAT=3" ;;
    *) echo "unknown config $1" >&2; exit 1 ;;
  esac
}
configs=("$@"); [ ${#configs[@]} -gt 0 ] || configs=(orig x0 a2x0 x1 x2 a2x2 x3 x4 x7 b1 b2 zc3 wb-x0 wb-x3)
"$HERE/run.sh" _warm > /dev/null 2>&1 || true            # converts the default tree once before the parallel runs
for c in "${configs[@]}"; do cfg "$c" > /dev/null; done
jobs_list=()
for c in "${configs[@]}"; do for t in $TARGETS; do jobs_list+=("$c@$t"); done; done
for c in x0 x1 x2 x3 x4 x7; do case " ${configs[*]} " in *" $c "*) jobs_list+=("$c@hier") ;; esac; done
one() {
  local c="${1%@*}" t="${1#*@}" e; e=$(cfg "$c")
  if [ "$t" = hier ]; then env $e FLATTEN=0 ABC_CLK=2000 "$HERE/run.sh" "$1" 2>&1 | tail -1
  else env $e ABC_CLK="$t" "$HERE/run.sh" "$1" 2>&1 | tail -1; fi
}
export -f one cfg; export HERE A2
printf '%s\n' "${jobs_list[@]}" | xargs -P "$PAR" -I{} bash -c 'one "$@"' _ {}
