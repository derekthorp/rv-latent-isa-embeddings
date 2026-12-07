#!/usr/bin/env bash
# CoreMark (HELD OUT): the generic "simple" port (clock()-based timing, stack memory), with a fixed
# iteration count so runs are deterministic. Two programs: the performance-run seeds and the
# validation-run seeds, each with its own set of known CRCs that core_main checks against built-in
# reference values and reports any mismatch as "ERROR! <list|matrix|state> crc". CHECK_CMD requires
# the crc lines to be present and no such error. ("Correct operation validated" is not used: it only
# prints after 10 wall-clock seconds, which means nothing under a simulator.)
source "$(dirname "$0")/../common.sh"
LIB=coremark
SRC="$CORPUS_ROOT/third_party/$LIB"
COMMIT=$(git -C "$SRC" rev-parse HEAD)
builds_reset_lib "$LIB"
for opt in $OPTS; do
  for mode in PERFORMANCE_RUN VALIDATION_RUN; do
    prog=coremark_$( [ $mode = PERFORMANCE_RUN ] && echo perf || echo valid )
    CHECK_CMD='grep -q crcfinal "$STDOUT_PATH" && ! grep -q "ERROR! .* crc" "$STDOUT_PATH"' \
    build_one "$LIB" "$prog" "$opt" "$COMMIT" \
      -I"$SRC" -I"$SRC/simple" -D$mode=1 -DITERATIONS=${COREMARK_ITERATIONS:-20} -DFLAGS_STR='"rv32imc"' \
      "$SRC"/core_list_join.c "$SRC"/core_main.c "$SRC"/core_matrix.c "$SRC"/core_state.c "$SRC"/core_util.c "$SRC"/simple/core_portme.c
  done
done
