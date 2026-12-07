#!/usr/bin/env bash
# SQLite 3.54.1 amalgamation: self-checking programs over ":memory:" databases.
# sqlite3.c is compiled once per opt level into corpus/build/sqlite/<opt>/sqlite3.o (same target
# flags as build_one, plus the SQLITE_* configuration below) and each harness links against it.
# The OS layer is corpus/lib/sqlite/vfs.c: SQLITE_OS_OTHER with a VFS that cannot open files,
# fixed randomness and a constant clock. main() returns 0 only when every query result matched.
source "$(dirname "$0")/../common.sh"
LIB=sqlite
SRC="$CORPUS_ROOT/third_party/sqlite-amalgamation/sqlite-amalgamation-3540100"
HARNESS="$CORPUS_ROOT/corpus/lib/sqlite"
COMMIT=amalgamation-3540100
SQLITE_DEFS=(-DSQLITE_OS_OTHER=1 -DSQLITE_THREADSAFE=0 -DSQLITE_OMIT_WAL -DSQLITE_TEMP_STORE=3
  -DSQLITE_OMIT_LOAD_EXTENSION -DSQLITE_OMIT_SHARED_CACHE -DSQLITE_OMIT_LOCALTIME
  -DSQLITE_DEFAULT_MEMSTATUS=0 -DSQLITE_ENABLE_MATH_FUNCTIONS -DSQLITE_ENABLE_FTS5 -DSQLITE_ENABLE_RTREE)
PROGS="${PROGS:-bulk_insert index_lookup join_groupby strings json window_cte txn_rollback prepared_bind vacuum_analyze fts_rtree}"

builds_reset_lib "$LIB"
for opt in $OPTS; do
  obj="$CORPUS_ROOT/corpus/build/$LIB/$opt/sqlite3.o"
  flags="$TARGET_FLAGS -$opt $COMMON_CFLAGS ${SQLITE_DEFS[*]}"
  if [ ! -s "$obj" ] || [ "$(cat "$obj.flags" 2>/dev/null)" != "$flags" ] || [ "$SRC/sqlite3.c" -nt "$obj" ]; then
    todo=0; for prog in $PROGS; do already_built "$LIB" "$prog" "$opt" || todo=1; done
    if [ "$todo" = 1 ]; then
      echo "  compiling sqlite3.c at -$opt"
      mkdir -p "$(dirname "$obj")"
      if $CC $flags -c "$SRC/sqlite3.c" -o "$obj" >> "$(build_log "$LIB")" 2>&1; then echo "$flags" > "$obj.flags"
      else echo "  FAIL compile sqlite3.c -$opt (see corpus/builds/$LIB.log)"; rm -f "$obj"; fi
    fi
  fi
  for prog in $PROGS; do
    build_one "$LIB" "$prog" "$opt" "$COMMIT" -I"$HARNESS" -I"$SRC" "${SQLITE_DEFS[@]}" \
      "$HARNESS/$prog.c" "$HARNESS/vfs.c" "$obj"
  done
done
