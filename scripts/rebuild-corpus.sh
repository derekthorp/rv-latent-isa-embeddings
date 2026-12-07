#!/usr/bin/env bash
# Rebuild and re-run every corpus library from scratch (FORCE=1), one after another, logging to
# corpus/builds/rebuild.log. Zephyr is skipped by default: it uses the Zephyr SDK's own toolchain and
# libc, so a change to our newlib toolchain does not affect it (pass --with-zephyr to include it).
# Usage: scripts/rebuild-corpus.sh [--with-zephyr] [lib ...]
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$ROOT/corpus/builds/rebuild.log"
with_zephyr=0; libs=()
for a in "$@"; do [ "$a" = --with-zephyr ] && with_zephyr=1 || libs+=("$a"); done
if [ ${#libs[@]} -eq 0 ]; then
  libs=(tacle-bench zlib littlefs lua mbedtls freertos-kernel picolibc mibench sqlite embench-iot coremark)
  [ $with_zephyr = 1 ] && libs+=(zephyr)
fi
: > "$LOG"
source "$ROOT/corpus/common.sh"
echo "toolchain: $(command -v $CC) ($($CC --version | head -1))" | tee -a "$LOG"
echo "multilib for rv32imc: $($CC -march=rv32imc -mabi=ilp32 -print-multi-directory)" | tee -a "$LOG"
for lib in "${libs[@]}"; do
  echo "===== $lib $(date +%T)" | tee -a "$LOG"
  FORCE=1 "$ROOT/corpus/lib/$lib.sh" >> "$LOG" 2>&1; echo "exit=$? $(date +%T)" | tee -a "$LOG"
done
echo "===== summary" | tee -a "$LOG"
for lib in "${libs[@]}"; do
  awk -F'\t' -v n=$lib 'NR>1{t++; if(($9=="0"&&$10+0>0)||$9=="NA")p++} END{printf "%-16s %3d/%3d\n", n, p, t}' "$ROOT/corpus/builds/$lib.tsv" | tee -a "$LOG"
done
