#!/usr/bin/env bash
# picolibc: a second libc implementation (tinystdio printf/scanf, picolibc string/malloc/libm) so the
# corpus has libc idioms that are not newlib's. picolibc is built once per opt level with meson for
# rv32imc/ilp32 only, installed under corpus/build/picolibc/install-<opt>, and every program links
# against it instead of newlib:
#   --specs=<install>/picolibc.specs   picolibc headers (-isystem), -L<install>/lib, -lc, libgcc
#   -nostartfiles crt0.S               corpus/lib/picolibc/crt0.S: pk-compatible user-mode entry
#   -T pk.ld                           GNU ld's default elf32lriscv script (text at 0x10000, as pk expects)
#   pkos.c                             write/read/_exit/sbrk(brk)/... over pk's Linux-numbered ecalls
# picolibc is configured with posix-console=true, so stdio goes through write(1, ...).
# Programs: self-checking picolibc tests from third_party/picolibc/test plus three local harnesses in
# corpus/lib/picolibc/progs. main() returns 0 only on success, so Spike's exit code is the verdict.
source "$(dirname "$0")/../common.sh"
LIB=picolibc
SRC="$CORPUS_ROOT/third_party/$LIB"
GLUE="$CORPUS_ROOT/corpus/lib/$LIB"
BDIR="$CORPUS_ROOT/corpus/build/$LIB"
COMMIT=$(git -C "$SRC" rev-parse HEAD)
MESON="${MESON:-$CORPUS_ROOT/toolchain/meson-venv/bin/meson}"
command -v "$MESON" >/dev/null 2>&1 || MESON=meson
JOBS="${JOBS:-4}"

# Build + install picolibc for one opt level (skipped when the install already exists).
build_picolibc() {
  local opt="$1" mopt
  case "$opt" in Os) mopt=s ;; O2) mopt=2 ;; O3) mopt=3 ;; O1) mopt=1 ;; Oz) mopt=z ;; *) echo "unknown opt $opt"; return 1 ;; esac
  local inst="$BDIR/install-$opt" mb="$BDIR/meson-$opt"
  [ -f "$inst/picolibc.specs" ] && [ -f "$inst/lib/libc.a" ] && return 0
  echo "== building picolibc -$opt (meson, rv32imc/ilp32)"
  rm -rf "$mb" "$inst"
  "$MESON" setup "$mb" "$SRC" --cross-file "$GLUE/cross-rv32imc.txt" \
      --prefix="$inst" -Dspecsdir="$inst" \
      -Dbuildtype=custom -Doptimization="$mopt" -Ddebug=true \
      -Dmultilib=false -Dsemihost=false -Dposix-console=true -Dthread-local-storage=false \
      -Dtests=false -Dpicocrt=false -Dio-long-long=true >> "$(build_log $LIB)" 2>&1 \
    && ninja -C "$mb" -j "$JOBS" install >> "$(build_log $LIB)" 2>&1 \
    || { echo "  FAIL picolibc build -$opt (see corpus/builds/$LIB.log)"; return 1; }
}

T="$SRC/test"
LTS="$T/libc-testsuite"
# prog | sources and extra args (relative to the vars above)
PROGS=(
  "lts-strtol|$LTS/strtol.c"
  "lts-qsort|$LTS/qsort.c"
  "lts-sscanf|$LTS/sscanf.c"
  "test-printf|$T/test-stdio/test-printf.c -I$T/test-stdio"
  "test-strtod|$T/test-stdlib/test-strtod.c"
  "test-malloc|$T/test-stdlib/test-malloc.c"
  "test-strftime|$T/test-strftime.c"
  "test-regex|$T/test-regex.c"
  "test-math-exp|$T/test-math/test-exp.c -I$T/test-math"
  "fmt-snprintf|$GLUE/progs/fmt-snprintf.c"
  "mem-align|$GLUE/progs/mem-align.c"
  "libm-consts|$GLUE/progs/libm-consts.c"
)

builds_reset_lib "$LIB"
for opt in $OPTS; do
  build_picolibc "$opt" || continue
  inst="$BDIR/install-$opt"
  link=(--specs="$inst/picolibc.specs" -nostartfiles -T "$GLUE/pk.ld" "$GLUE/crt0.S" "$GLUE/pkos.c")
  for entry in "${PROGS[@]}"; do
    prog="${entry%%|*}"
    # shellcheck disable=SC2206
    args=(${entry#*|})
    build_one "$LIB" "$prog" "$opt" "$COMMIT" "${link[@]}" "${args[@]}"
  done
done
