#!/usr/bin/env bash
# Week 7: the per-site cycle measurement, end to end (F26). For every layout seed, build the marked reference
# and rewritten suites, profile them on the matching core, and split each cycle difference by site.
#   ibex/run-sites.sh                 seeds 0..4 (0 = the ordinary layout), JOBS parallel simulations
#   SEEDS="0 1" ibex/run-sites.sh
#   XFLAGS="-fno-schedule-insns -fno-schedule-insns2" XTAG=nosched ibex/run-sites.sh   (compiler experiment)
# Runs that already have a results table are skipped (FORCE=1 redoes them).
# Outputs: results/embench/<variant>-L<s>-x<N>.tsv (counters), build/profile/ (per-PC profiles, not kept in
# git), results/embench/sites_*.tsv (ibex/site_profile.py), summarised by ibex/site_summary.py.
set -euo pipefail
source "$(dirname "$0")/env.sh"
SEEDS="${SEEDS:-0 1 2 3 4}"; export JOBS="${JOBS:-8}" PROFILE=1
tag="${XTAG:+"+$XTAG"}"
run() {  # variant xrvlat
  local res="$IBEX_DIR/results/embench/$1-x$2.tsv"
  if [ "${FORCE:-0}" != 1 ] && [ -s "$res" ] && [ -d "$BUILD/profile/$1-x$2" ]; then echo "skip $1 on x$2"; return; fi
  "$IBEX_DIR/run-embench.sh" "$1" "$2"
}
for s in $SEEDS; do
  for v in base a1a2a4 zba-gcc zba-a2a4; do
    [ "${FORCE:-0}" != 1 ] && [ -d "$BUILD/embench/$v$tag-L$s/O2" ] && [ "$(ls "$BUILD/embench/$v$tag-L$s"/O*/*.elf 2>/dev/null | wc -l)" -ge 38 ] \
      || LAYOUT=$s "$IBEX_DIR/build-embench.sh" "$v" > "$BUILD/embench-$v$tag-L$s.build.log" 2>&1
  done
  run "base$tag-L$s" 0; run "base$tag-L$s" 4; run "a1a2a4$tag-L$s" 3; run "zba-gcc$tag-L$s" 3; run "zba-a2a4$tag-L$s" 3
  python3 "$IBEX_DIR/site_profile.py" "base$tag-L$s" 0 "a1a2a4$tag-L$s" 3 | tail -n +2
  python3 "$IBEX_DIR/site_profile.py" "base$tag-L$s" 0 "base$tag-L$s" 4 | tail -n +2
  python3 "$IBEX_DIR/site_profile.py" "zba-gcc$tag-L$s" 3 "zba-a2a4$tag-L$s" 3 | tail -n +2
done
