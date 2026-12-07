#!/usr/bin/env bash
# littlefs: one self-checking harness per program in corpus/lib/littlefs/, each linked with
# lfs.c, lfs_util.c and the RAM block device. main() returns 0 only if every check held.
# Asserts stay on (LFS_ASSERT -> assert); debug/warn/error printing is compiled out.
source "$(dirname "$0")/../common.sh"
LIB=littlefs
SRC="$CORPUS_ROOT/third_party/$LIB"
HARNESS="$CORPUS_ROOT/corpus/lib/$LIB"
COMMIT=$(git -C "$SRC" rev-parse HEAD)
LFS_SRCS=("$SRC/lfs.c" "$SRC/lfs_util.c" "$SRC/bd/lfs_rambd.c")
LFS_DEFS=(-I"$SRC" -I"$HARNESS" -DLFS_NO_DEBUG -DLFS_NO_WARN -DLFS_NO_ERROR)
builds_reset_lib "$LIB"
PROGS="${PROGS:-mount file_rw dirs seek_truncate rename_remove wear persist attrs fs_size badblocks powerloss multiversion}"
for prog in $PROGS; do
  extra=()
  case "$prog" in
    multiversion) extra=(-DLFS_MULTIVERSION) ;;
  esac
  for opt in $OPTS; do
    build_one "$LIB" "$prog" "$opt" "$COMMIT" "${LFS_DEFS[@]}" ${extra[@]+"${extra[@]}"} "$HARNESS/$prog.c" "${LFS_SRCS[@]}"
  done
done
