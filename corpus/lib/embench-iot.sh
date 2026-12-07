#!/usr/bin/env bash
# Embench-IoT (HELD OUT): src/<prog>/*.c + support/ -> one ELF per program.
# main() returns 0 only if verify_benchmark() accepts the result.
# Board support (no-op triggers, CPU_MHZ=1) is in corpus/lib/embench-iot/.
# These rows must never be used in pattern discovery; see README.md (Corpus).
source "$(dirname "$0")/../common.sh"
LIB=embench-iot
SRC="$CORPUS_ROOT/third_party/$LIB"
HERE="$CORPUS_ROOT/corpus/lib/$LIB"
COMMIT=$(git -C "$SRC" rev-parse HEAD)
builds_reset_lib "$LIB"
for d in "$SRC"/src/*/; do
  prog=$(basename "$d")
  extra=()
  # wikisort typedefs its own `bool`, which is a keyword in the C23 default of gcc 16.
  [ "$prog" = wikisort ] && extra=(-std=gnu17)
  for opt in $OPTS; do
    # GLOBAL_SCALE_FACTOR goes on the command line: a few benchmarks use it without including support.h.
    build_one "$LIB" "$prog" "$opt" "$COMMIT" \
      -I"$SRC/support" -I"$HERE" -DHAVE_CONFIG_H -DGLOBAL_SCALE_FACTOR=1 -DWARMUP_HEAT=1 -ffunction-sections "${extra[@]}" \
      "$SRC"/support/main.c "$SRC"/support/beebsc.c "$SRC"/support/chip.c "$HERE"/boardsupport.c "$d"*.c
  done
done
