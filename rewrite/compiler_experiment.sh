#!/usr/bin/env bash
# Week 7 (F29): how much do the new instructions save when GCC optimises less, or with one pass switched off?
# Embench-IoT only (held out), plain compiler against the rewriter's a1,a2,a4, instruction counts on Spike.
#   rewrite/compiler_experiment.sh        -> rewrite/out/{baseline,a1a2a4}+{levels,nosched,noivopts}, then the table
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
pids=()
run() {  # tag opts flags
  for v in baseline a1a2a4; do
    XTAG="$1" OPTS="$2" XFLAGS="$3" "$HERE/build.sh" "$v" embench-iot > "$HERE/out/build_$v+$1.log" 2>&1 &
    pids+=($!)
  done
}
run levels   "O0 O1" ""
run nosched  "O2 Os" "-fno-schedule-insns -fno-schedule-insns2"
run noivopts "O2 Os" "-fno-ivopts"
run nosched1 "O2 Os" "-fno-schedule-insns"      # the two scheduling passes separately
run nosched2 "O2 Os" "-fno-schedule-insns2"
for t in size sifive-e20 generic-ooo sifive-7-series; do run "tune-$t" "O2 Os" "-mtune=$t"; done   # does a tuning target do the same?
for p in "${pids[@]}"; do wait "$p" || { echo "a build failed (rewrite/out/build_*.log); table not regenerated"; exit 1; }; done
"$HERE/../.venv/bin/python" "$HERE/compiler_experiment.py"
