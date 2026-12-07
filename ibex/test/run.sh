#!/usr/bin/env bash
# Week-6 unit tests: random directed programs (gen_fuse_test.py) on Spike and on the patched Ibex models,
# compared commit by commit (compare_trace.py). Needs the models from `XRVLAT=N ibex/build-sim.sh` for
# N in 0 3 4 7 and the patched Spike (spike/build.sh).
#   ibex/test/run.sh            # SEEDS="1 2 3 4 5 6" by default
#   SEEDS="$(seq 1 40)" ibex/test/run.sh
# Matrix (Spike ISA -> Ibex configs, expected fusion):
#   base  rv32imc        -> x0 (none), x3 (none), x4 (yes), x7 (yes)      fusable pairs and near misses
#   ext   +zba_xrvlat    -> x3 (none), x7 (yes)                          explicit sh{k}add, lw.idx, lbu.idx
#   neg   rv32imc        -> x0 (none), x4 (yes)                           explicit ones must trap (mcause 2)
# Odd seeds also take random timer interrupts on Ibex.
# IBEX_WB=1 ibex/test/run.sh (week 7) runs the 3-stage models instead (sim-small-x{0,3}-wb): fusion is
# 2-stage only, so the matrix is base -> x0, x3; ext -> x3; neg -> x0 (4 comparisons per seed).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/../env.sh"
SPIKE="$REPO_ROOT/toolchain/spike-ext/bin/spike"
OUT="$BUILD/test${IBEX_WB:+-wb}"; mkdir -p "$OUT"
SEEDS="${SEEDS:-1 2 3 4 5 6}"
CC="${RV_PREFIX}gcc"
LD="$IBEX_SRC_ORIG/examples/sw/simple_system/common/link.ld"
fails=0; passes=0
SUMMARY="$OUT/summary.txt"; : > "$SUMMARY"

run_one() {   # kind seed spike_isa "configs" expect
  local kind=$1 seed=$2 isa=$3 cfgs=$4 expect=$5 flags=""
  local name="${kind}_${seed}"
  [ "$kind" = ext ] && flags="--ext"
  [ "$kind" = neg ] && flags="--neg"
  [ $((seed % 2)) = 1 ] && flags="$flags --irq"
  python3 "$HERE/gen_fuse_test.py" --seed "$seed" $flags -o "$OUT/$name.S" || return 1
  "$CC" -march=rv32imc_zicsr_zba -mabi=ilp32 -nostdlib -nostartfiles -static -T "$LD" \
    -Wl,--no-warn-rwx-segments "$OUT/$name.S" -o "$OUT/$name.elf" || return 1
  timeout 120 "$SPIKE" --isa="$isa" -m0x20000:0x20000,0x100000:0x40000 --log-commits \
    "$OUT/$name.elf" 2> "$OUT/$name.spike.log" > /dev/null || { echo "spike failed on $name"; return 1; }
  for x in $cfgs; do
    local e=$expect
    [ "$expect" = "fuse" ] && { [ $((x & 4)) != 0 ] && e=yes || e=no; }
    XRVLAT=$x TRACE=1 "$IBEX_DIR/run.sh" "$OUT/$name.elf" > "$OUT/$name.x$x.out" 2>&1 \
      || { echo "ibex x$x failed on $name"; fails=$((fails+1)); continue; }
    local tr="$BUILD/run/$IBEX_CONFIG-x$x${IBEX_WB:+-wb}/$name/trace_core_00000000.log"
    if res=$(python3 "$HERE/compare_trace.py" --expect-fusion "$e" "$OUT/$name.elf" "$tr" "$OUT/$name.spike.log"); then
      passes=$((passes+1)); line="PASS"
    else
      fails=$((fails+1)); line="FAIL"
    fi
    printf '%-4s %-8s x%-2s %s\n' "$line" "$name" "$x" "$(echo "$res" | head -12)" | tee -a "$SUMMARY"
    rm -f "$tr"
  done
  rm -f "$OUT/$name.spike.log"
}

# A failure to generate, assemble or run Spike counts as failing every comparison of that program.
if [ -n "${IBEX_WB:-}" ]; then m_base="0 3" m_ext="3" m_neg="0" per=4; else m_base="0 3 4 7" m_ext="3 7" m_neg="0 4" per=8; fi
for s in $SEEDS; do
  run_one base "$s" rv32imc_zicsr            "$m_base" fuse || fails=$((fails+$(echo $m_base | wc -w)))
  run_one ext  "$s" rv32imc_zicsr_zba_xrvlat "$m_ext"  fuse || fails=$((fails+$(echo $m_ext | wc -w)))
  run_one neg  "$s" rv32imc_zicsr            "$m_neg"  fuse || fails=$((fails+$(echo $m_neg | wc -w)))
done
expected=$(( $(echo $SEEDS | wc -w) * per ))
echo "== $passes passed, $fails failed, $expected expected (summary: $SUMMARY)"
[ "$fails" = 0 ] && [ "$passes" = "$expected" ]
