#!/usr/bin/env bash
# Lua 5.5 (third_party/lua): the interpreter core and standard libraries compiled with a small
# host main (lib/lua/host.c) that runs one embedded Lua chunk and returns 0 only if the chunk
# finished without raising an error. Chunks are self-checking testes/ scripts (run with
# _port=_soft=_nomsg=true; lib/lua/<prog>.sed, when present, trims or splits the script) plus
# synthetic workloads (lib/lua/bench_*.lua). The chunk is embedded as a C array, so nothing is read at runtime.
# luai_makeseed is fixed so string hashing and math.random are deterministic.
source "$(dirname "$0")/../common.sh"
LIB=lua
SRC="$CORPUS_ROOT/third_party/$LIB"
HARNESS="$CORPUS_ROOT/corpus/lib/$LIB"
GEN="$CORPUS_ROOT/corpus/build/$LIB/gen"
COMMIT=$(git -C "$SRC" rev-parse HEAD)
# Each entry is PROG or PROG:TESTES_SCRIPT (several programs can be cut from one script).
# Every program is kept under ~10M user instructions so it finishes within SPIKE_TIMEOUT=300 even
# on a heavily loaded host (commit logging runs at ~30-150k instructions/s).
TESTES="${LUA_TESTES-strings math_a:math math_b:math sort closure constructs_a:constructs constructs_b:constructs utf8 vararg tpack pm events}"
SYNTH="${LUA_SYNTH-bench_fib_tables bench_strings}"
CORE=()
for f in "$SRC"/*.c; do
  case "$(basename "$f")" in lua.c|luac.c|onelua.c|ltests.c) ;; *) CORE+=("$f") ;; esac
done
mkdir -p "$GEN"
builds_reset_lib "$LIB"
export CHECK_CMD='tail -n 1 "$STDOUT_PATH" | grep -q "^PASS "'

gen_chunk() {   # gen_chunk PROG SRC.lua -> $GEN/PROG.lua, $GEN/PROG_chunk.c
  local prog="$1" in="$2"
  if [ -f "$HARNESS/$prog.sed" ]; then sed -f "$HARNESS/$prog.sed" "$in" > "$GEN/$prog.lua"
  else cp "$in" "$GEN/$prog.lua"; fi
  "$HARNESS/embed.sh" "$prog" "$GEN/$prog.lua" > "$GEN/${prog}_chunk.c"
}

run_prog() {
  local prog="$1"
  for opt in $OPTS; do
    build_one "$LIB" "$prog" "$opt" "$COMMIT" -I"$SRC" '-Dluai_makeseed()=0x5eedu' \
      "$HARNESS/host.c" "$GEN/${prog}_chunk.c" "${CORE[@]}"
  done
}

for t in $TESTES; do p=${t%%:*}; f=${t#*:}; gen_chunk "$p" "$SRC/testes/$f.lua"; run_prog "$p"; done
for s in $SYNTH;  do gen_chunk "$s" "$HARNESS/$s.lua"; run_prog "$s"; done
