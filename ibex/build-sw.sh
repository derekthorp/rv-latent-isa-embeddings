#!/usr/bin/env bash
# Build the simple-system programs with our toolchain, out of tree (nothing is written into
# third_party/). ELFs land in ibex/build/sw/.
#   ibex/build-sw.sh                        # hello_test and coremark
#   OPT=-Os COREMARK_ITERATIONS=10 ibex/build-sw.sh   # defaults: -O2, 20 iterations
set -euo pipefail
source "$(dirname "$0")/env.sh"
OPT="${OPT:--O2}"
COREMARK_ITERATIONS="${COREMARK_ITERATIONS:-20}"   # 20 = corpus/lib/coremark.sh
OUT="$BUILD/sw"
mkdir -p "$OUT"
CC="${RV_PREFIX}gcc"
COMMON="$IBEX_SRC/examples/sw/simple_system/common"
# Flags follow examples/sw/simple_system/common/common.mk, with our -march/-mabi.
BASE_CFLAGS="$RV_ARCH -static -mcmodel=medany -Wall -g -fvisibility=hidden -nostdlib -nostartfiles -ffreestanding"
LDFLAGS="-T $COMMON/link.ld -Wl,--no-warn-rwx-segments"

# hello_test: unchanged Ibex sources, common.mk's -Os.
"$CC" $BASE_CFLAGS -Os -I"$COMMON" \
  "$COMMON/crt0.S" "$COMMON/simple_system_common.c" \
  "$IBEX_SRC/examples/sw/simple_system/hello_test/hello_test.c" \
  $LDFLAGS -o "$OUT/hello_test.elf"
echo "built $OUT/hello_test.elf"

# CoreMark: upstream EEMBC sources (third_party/coremark, the corpus commit) + our port in
# ibex/sw/coremark (derived from Ibex's examples/sw/benchmarks/coremark/ibex port).
PORT="$IBEX_DIR/sw/coremark"
CM_FLAGS="$OPT -DPERFORMANCE_RUN=1 -DITERATIONS=$COREMARK_ITERATIONS -DTOTAL_DATA_SIZE=2000 -DMAIN_HAS_NOARGC=1"
"$CC" $BASE_CFLAGS $CM_FLAGS -DFLAGS_STR="\"$RV_ARCH $OPT\"" -DCOMPILER_FLAGS="\"$RV_ARCH $OPT\"" \
  -I"$PORT" -I"$COREMARK_SRC" -I"$COMMON" \
  "$COMMON/crt0.S" "$COMMON/simple_system_common.c" \
  "$PORT/core_portme.c" "$PORT/ee_printf.c" "$COREMARK_SRC/barebones/cvt.c" \
  "$COREMARK_SRC"/core_list_join.c "$COREMARK_SRC"/core_main.c "$COREMARK_SRC"/core_matrix.c \
  "$COREMARK_SRC"/core_state.c "$COREMARK_SRC"/core_util.c \
  $LDFLAGS -Xlinker -Map="$OUT/coremark.map" -lm -lgcc -o "$OUT/coremark.elf"
echo "built $OUT/coremark.elf (ITERATIONS=$COREMARK_ITERATIONS, $OPT)"
