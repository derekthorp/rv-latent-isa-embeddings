#!/usr/bin/env bash
# TACLeBench: bench/{kernel,sequential,app,test}/<prog>/*.c -> one ELF per program.
# main() returns 0 when the built-in self-check passes, so Spike's exit code is the verdict.
# bench/parallel is skipped: it targets AVR/pthread environments, not bare metal.
source "$(dirname "$0")/../common.sh"
LIB=tacle-bench
SRC="$CORPUS_ROOT/third_party/$LIB"
COMMIT=$(git -C "$SRC" rev-parse HEAD)
builds_reset_lib "$LIB"
for group in kernel sequential app test; do
  for d in "$SRC"/bench/$group/*/; do
    prog=$(basename "$d")
    for opt in $OPTS; do
      build_one "$LIB" "$prog" "$opt" "$COMMIT" "$d"*.c
    done
  done
done
