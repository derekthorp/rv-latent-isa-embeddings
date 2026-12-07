#!/usr/bin/env bash
# zlib: the library is compiled from source into every program (no separate archive), so each
# ELF is one self-contained run. Programs:
#   example      zlib's test/example.c: compress/uncompress, gz* file I/O through pk's host file
#                syscalls (writes a scratch .gz under corpus/build), deflate/inflate, large and
#                flushed streams, inflateSync, preset dictionary
#   infcover     zlib's test/infcover.c: inflate / inflateBack / inftrees / inffast coverage,
#                including error paths and a tracking allocator; failures trip assert()
#   zl_*         harnesses in corpus/lib/zlib/ (see the header comment of each file)
# Every program exits 0 only when its checks pass. corpus/lib/zlib/stderr_to_stdout.c is linked
# into all of them so target stderr (which pk forwards to the same host stream as Spike's commit
# log) cannot leak lines into counts.awk.
source "$(dirname "$0")/../common.sh"
LIB=zlib
SRC="$CORPUS_ROOT/third_party/$LIB"
HERE="$CORPUS_ROOT/corpus/lib/$LIB"
COMMIT=$(git -C "$SRC" rev-parse HEAD)
ZSRC=()
for f in adler32 compress crc32 deflate gzclose gzlib gzread gzwrite infback inffast inflate inftrees trees uncompr zutil; do
  ZSRC+=("$SRC/$f.c")
done
EXTRA=(-I"$SRC" -I"$HERE" "$HERE/stderr_to_stdout.c" "${ZSRC[@]}")
builds_reset_lib "$LIB"

for opt in $OPTS; do
  gzdir="$CORPUS_ROOT/corpus/build/$LIB/$opt"; mkdir -p "$gzdir"
  RUN_ARGS="$gzdir/example-foo.gz" \
  CHECK_CMD='grep -q "^inflate with dictionary: hello, hello!$" "$STDOUT_PATH"' \
    build_one "$LIB" example "$opt" "$COMMIT" "$SRC/test/example.c" "${EXTRA[@]}"
  CHECK_CMD='grep -q "^copy direct from output" "$STDOUT_PATH"' \
    build_one "$LIB" infcover "$opt" "$COMMIT" "$SRC/test/infcover.c" "${EXTRA[@]}"
done
for prog in zl_levels zl_checksums zl_gzip zl_raw zl_infback zl_dict; do
  for opt in $OPTS; do
    CHECK_CMD="grep -q '^$prog OK' \"\$STDOUT_PATH\"" \
      build_one "$LIB" "$prog" "$opt" "$COMMIT" "$HERE/$prog.c" "${EXTRA[@]}"
  done
done
