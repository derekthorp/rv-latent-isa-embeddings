#!/usr/bin/env bash
# Shared build convention for every corpus library. Source this from corpus/lib/<name>.sh.
#
#   build_one LIB PROG OPT SRC_COMMIT  <cc args...>
#     compiles with the fixed target flags at -O$OPT into corpus/build/LIB/OPT/PROG.elf,
#     runs it on Spike under the 32-bit pk, keeps the user-mode commit trace (gzipped),
#     and appends one row to corpus/builds.tsv.
#
# Layout (all gitignored except builds.tsv):
#   corpus/build/<lib>/<Os|O2>/<prog>.elf
#   corpus/counts/<lib>/<Os|O2>/<prog>.pc.tsv       per-address execution counts (user mode only)
#   corpus/counts/<lib>/<Os|O2>/<prog>.edge.tsv     taken-branch / jump edge counts
#   corpus/builds/<lib>.tsv                         one row per (prog, opt); corpus/builds/<lib>.log is the compiler log
# Full traces are not kept: a loop that runs a million times is one row in pc.tsv.
# Set FULL_TRACE=1 to also keep corpus/traces/<lib>/<opt>/<prog>.trace.gz for a program.
# Re-running a driver skips (lib, prog, opt) rows that already passed; failed rows are retried.
#
# Per-call hooks (set as env vars around a build_one call; all optional):
#   BARE=1          run `spike elf` with no proxy kernel (bare-metal image linked at 0x80000000 that
#                   exits via HTIF tohost); counts then include all privilege levels, not just user mode
#   RUN_ARGS="..."  argv passed to the program (pk forwards them)
#   CHECK_CMD="..." shell snippet run after Spike with $STDOUT_PATH set to the captured stdout;
#                   a non-zero status marks the row spike_exit=99 (check failed) even if the program exited 0
#   STATIC_ONLY=1   compile and record the ELF but do not run (spike_exit=NA, no counts)
# Program stdout is always captured to corpus/counts/<lib>/<opt>/<prog>.stdout.
set -uo pipefail
CORPUS_ROOT="${CORPUS_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
# Prefer the project-built toolchain (rv32imc multilib, so newlib/libgcc are compressed too) when present.
# Its binaries are riscv32-unknown-elf-*; bin-compat/ holds riscv64-unknown-elf-* symlinks so drivers that
# name the tools directly keep working. Build it with scripts/setup-toolchain.sh.
if [ -d "$CORPUS_ROOT/toolchain/rv32imc/bin-compat" ]; then export PATH="$CORPUS_ROOT/toolchain/rv32imc/bin-compat:$PATH"; fi
# Same for a Spike built from source (Linux has no bottled one); SPIKE=path/to/spike overrides, e.g. the
# week-5 custom-extension build in toolchain/spike-ext.
if [ -d "$CORPUS_ROOT/toolchain/spike/bin" ]; then export PATH="$CORPUS_ROOT/toolchain/spike/bin:$PATH"; fi
SPIKE="${SPIKE:-spike}"
CC="${CC:-riscv64-unknown-elf-gcc}"              # rewrite/cc-rewrite.sh substitutes a wrapper here
SIZE=riscv64-unknown-elf-size
PK32="$CORPUS_ROOT/toolchain/pk32/riscv32-unknown-elf/bin/pk"
TARGET_FLAGS="${TARGET_FLAGS:--march=rv32imc -mabi=ilp32}"
SPIKE_ISA="${SPIKE_ISA:-rv32imac}"         # rv32imac_zba_xrvlat for rewritten binaries on toolchain/spike-ext
# Outputs (build/, counts/, builds/, traces/) go under OUT_ROOT so a rewriter variant never overwrites the corpus.
OUT_ROOT="${OUT_ROOT:-$CORPUS_ROOT}"
COMMON_CFLAGS="-g -Wno-unknown-pragmas -Wno-implicit-function-declaration"
OPTS="${OPTS:-Os O2}"
SPIKE_TIMEOUT="${SPIKE_TIMEOUT:-1800}"     # seconds per program
COUNTS_AWK="$CORPUS_ROOT/corpus/counts.awk"
AWK=$(command -v gawk || echo awk)        # gawk reduces a trace ~2.5x faster than macOS awk; same output
# Per-library manifest and compiler log, so libraries can be built concurrently.
builds_file() { echo "$OUT_ROOT/corpus/builds/$1.tsv"; }
build_log()   { echo "$OUT_ROOT/corpus/builds/$1.log"; }

builds_header() {
  local BUILDS; BUILDS=$(builds_file "$1"); mkdir -p "$(dirname "$BUILDS")"
  [ -s "$BUILDS" ] || printf 'lib\tprog\topt\tsrc_commit\tflags\telf\telf_sha256\ttext_bytes\tspike_exit\tuser_insns\tcounts\tbuilt_utc\n' > "$BUILDS"
}

# Drop earlier rows for this lib that did not pass, so a re-run retries them and skips the rest.
# FORCE=1 drops every row for the lib.
builds_reset_lib() {
  local lib="$1"; builds_header "$lib"; local BUILDS; BUILDS=$(builds_file "$lib")
  # A row counts as passed only with exit 0 and a positive instruction total (or NA for static-only),
  # so a row whose count was lost is retried rather than skipped forever.
  awk -F'\t' -v l="$lib" -v f="${FORCE:-0}" 'NR==1 || $1!=l || (f==0 && (($9=="0" && $10+0>0) || $9=="NA"))' "$BUILDS" > "$BUILDS.tmp" && mv "$BUILDS.tmp" "$BUILDS"
}
already_built() { awk -F'\t' -v l="$1" -v p="$2" -v o="$3" 'NR>1 && $1==l && $2==p && $3==o {f=1} END{exit !f}' "$(builds_file "$1")"; }

build_one() {
  local lib="$1" prog="$2" opt="$3" commit="$4"; shift 4
  local BUILDS BUILD_LOG; BUILDS=$(builds_file "$lib"); BUILD_LOG=$(build_log "$lib"); builds_header "$lib"
  if already_built "$lib" "$prog" "$opt"; then printf '  %-14s %-3s skip (already built)\n' "$prog" "$opt"; return 0; fi
  local bdir="$OUT_ROOT/corpus/build/$lib/$opt" cdir="$OUT_ROOT/corpus/counts/$lib/$opt"
  mkdir -p "$bdir" "$cdir"
  local elf="$bdir/$prog.elf" counts="$cdir/$prog"
  local flags="$TARGET_FLAGS -$opt $COMMON_CFLAGS"
  local exit_code user_insns sha text
  if ! $CC $flags -o "$elf" "$@" -lm >> "$BUILD_LOG" 2>&1; then
    echo "  FAIL compile $lib/$prog/$opt (see corpus/build.log)"
    printf '%s\t%s\t%s\t%s\t%s\t\t\t\tCOMPILE_FAIL\t\t\t%s\n' "$lib" "$prog" "$opt" "$commit" "$flags" "$(date -u +%FT%TZ)" >> "$BUILDS"
    return 1
  fi
  sha=$(shasum -a 256 "$elf" | cut -c1-16)
  text=$($SIZE -A "$elf" | awk '$1==".text"{print $2}')
  if [ "${STATIC_ONLY:-0}" = 1 ]; then
    printf '  %-14s %-3s static-only text=%s\n' "$prog" "$opt" "$text"
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\tNA\t\t\t%s\n' \
      "$lib" "$prog" "$opt" "$commit" "$flags" "${elf#$OUT_ROOT/}" "$sha" "$text" "$(date -u +%FT%TZ)" >> "$BUILDS"
    return 0
  fi
  # Run with commit logging, reducing the stream to count tables on the fly.
  local payload=("$PK32") maxpriv=0
  if [ "${BARE:-0}" = 1 ]; then payload=(); maxpriv=3; fi
  local stdout_path="$counts.stdout"
  rm -f "$counts.pc.tsv" "$counts.edge.tsv"   # never let a failed run read a stale table
  # The commit log is written to fd 3 (--log=/dev/fd/3 is block-buffered; Spike's stderr logging is
  # unbuffered and ~12x slower) and flows down a pipe into the reducer. Program stdout and stderr go
  # to the .stdout file. A pipe, not a process substitution: with pipefail the pipeline returns only
  # once the reducer has finished writing pc.tsv, and PIPESTATUS[0] is Spike's (or timeout's) exit code.
  if [ "${FULL_TRACE:-0}" = 1 ]; then
    local tdir="$OUT_ROOT/corpus/traces/$lib/$opt"; mkdir -p "$tdir"
    timeout "$SPIKE_TIMEOUT" "$SPIKE" --isa="$SPIKE_ISA" --log-commits --log=/dev/fd/3 "${payload[@]}" "$elf" ${RUN_ARGS:-} \
        3>&1 1>"$stdout_path" 2>&1 | $AWK -v maxpriv=$maxpriv '$1=="core" && $3<=maxpriv' | gzip -1 > "$tdir/$prog.trace.gz"
    exit_code=${PIPESTATUS[0]}
    gzip -dc "$tdir/$prog.trace.gz" | $AWK -v maxpriv=$maxpriv -v out="$counts" -f "$COUNTS_AWK"
  else
    timeout "$SPIKE_TIMEOUT" "$SPIKE" --isa="$SPIKE_ISA" --log-commits --log=/dev/fd/3 "${payload[@]}" "$elf" ${RUN_ARGS:-} \
        3>&1 1>"$stdout_path" 2>&1 | $AWK -v maxpriv=$maxpriv -v out="$counts" -f "$COUNTS_AWK"
    exit_code=${PIPESTATUS[0]}
  fi
  if [ "$exit_code" -eq 0 ] && [ -n "${CHECK_CMD:-}" ]; then
    if ! STDOUT_PATH="$stdout_path" bash -c "$CHECK_CMD" >> "$BUILD_LOG" 2>&1; then exit_code=99; fi
  fi
  user_insns=$(awk -F'\t' '{s+=$3} END{print s+0}' "$counts.pc.tsv")
  local status="ok"; [ "$exit_code" -eq 0 ] || status="exit=$exit_code"; [ "$exit_code" -eq 99 ] && status="check-fail"
  printf '  %-14s %-3s %-9s text=%-7s user_insns=%s\n' "$prog" "$opt" "$status" "$text" "$user_insns"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$lib" "$prog" "$opt" "$commit" "$flags" "${elf#$OUT_ROOT/}" "$sha" "$text" "$exit_code" "$user_insns" "${counts#$OUT_ROOT/}" "$(date -u +%FT%TZ)" >> "$BUILDS"
}
