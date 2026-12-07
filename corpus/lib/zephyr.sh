#!/usr/bin/env bash
# Zephyr RTOS: a handful of kernel samples/tests built for qemu_riscv32 by Zephyr's own CMake build,
# then run bare-metal on Spike (BARE semantics: no pk, counts include M mode, where Zephyr lives).
#
# Zephyr links the ELF itself, so this driver cannot use build_one; it reproduces build_one's
# manifest row (same columns, same counts layout) directly.
#
# Toolchain: Zephyr SDK 1.0.1 (minimal bundle + riscv64-zephyr-elf only), toolchain/zephyr-sdk-1.0.1,
#   riscv64-zephyr-elf-gcc (Zephyr SDK 1.0.1) 14.3.0, binutils 2.43.1 -- NOT the corpus gcc 16.1.
# Python deps (west, pyelftools, ...): toolchain/zephyr-venv (scripts/requirements-base.txt).
# No west workspace: CMake is invoked directly with ZEPHYR_BASE; ZEPHYR_MODULES names only our own
#   out-of-tree module corpus/lib/zephyr-spike, so no external modules (hal, cmsis, ...) are fetched.
#
# Board: qemu_riscv32 (RAM at 0x80000000, CLINT at 0x02000000, ns16550 at 0x10000000 -- Spike models
#   all three, so the console works unchanged). Adjustments, all from outside third_party/:
#   - spike.overlay drops a/f/d from the cpu's riscv,isa-extensions, so Zephyr's real march becomes
#     rv32imc_zicsr_zifencei (atomics fall back to CONFIG_ATOMIC_OPERATIONS_C), matching the corpus.
#   - CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC=100000: Spike's mtime advances once per 100 instructions, so
#     telling Zephyr the timer is 100 kHz makes 1 ms of kernel time ~10k instructions, not ~1M.
#   - the zephyr-spike module defines tohost/fromhost and exits through HTIF when main() returns
#     (-Wl,--wrap=main), or after SPIKE_EXIT_MS of kernel time for samples that loop forever.
# Opt levels: Os = Zephyr default (CONFIG_SIZE_OPTIMIZATIONS), O2 = CONFIG_SPEED_OPTIMIZATIONS=y.
# Env: STATIC_ONLY=1 skips Spike; ONLY="prog ..." limits the samples; JOBS (default 4) is ninja parallelism; FORCE=1 rebuilds everything.
source "$(dirname "$0")/../common.sh"
LIB=zephyr
ZEPHYR_BASE="$CORPUS_ROOT/third_party/zephyr"
SDK="$CORPUS_ROOT/toolchain/zephyr-sdk-1.0.1"
VENV="$CORPUS_ROOT/toolchain/zephyr-venv"
MOD="$CORPUS_ROOT/corpus/lib/zephyr-spike"
BOARD=qemu_riscv32
JOBS="${JOBS:-4}"
SPIKE_MAX_INSNS="${SPIKE_MAX_INSNS:-300000000}"
export ZEPHYR_BASE ZEPHYR_TOOLCHAIN_VARIANT=zephyr ZEPHYR_SDK_INSTALL_DIR="$SDK" PATH="$VENV/bin:$PATH"
for need in "$SDK/gnu/riscv64-zephyr-elf/bin/riscv64-zephyr-elf-gcc" "$VENV/bin/west" "$ZEPHYR_BASE/VERSION"; do
  [ -e "$need" ] || { echo "missing $need (see header of $0)"; exit 1; }
done
COMMIT=$(git -C "$ZEPHYR_BASE" rev-parse HEAD)
ZCC_VER=$("$SDK/gnu/riscv64-zephyr-elf/bin/riscv64-zephyr-elf-gcc" -dumpversion)

# prog | source dir (relative to ZEPHYR_BASE) | SPIKE_EXIT_MS (- = exit when main() returns) | success regex in
# stdout | extra cmake args (optional) | UART input, printf format (optional; Spike's ns16550 reads stdin)
SAMPLES='
hello_world|samples/hello_world|-|Hello World!
synchronization|samples/synchronization|2100|thread_b: Hello World from
philosophers|samples/philosophers|3000|EATING
metairq_dispatch|samples/kernel/metairq_dispatch|4500|MetaIRQ Test Complete
condvar|samples/kernel/condition_variables/condvar|-|Waited and joined with 3 threads
msg_queue|samples/kernel/msg_queue|1000|CBA012345
kernel_common|tests/kernel/common|-|PROJECT EXECUTION SUCCESSFUL
schedule_api|tests/kernel/sched/schedule_api|-|PROJECT EXECUTION SUCCESSFUL
c_lib|tests/lib/c_lib/common|-|PROJECT EXECUTION SUCCESSFUL
shell_module|samples/subsys/shell/shell_module|500|^pong|-DCONFIG_SHELL_BACKEND_SERIAL_INTERRUPT_DRIVEN=n|help\rkernel version\rkernel uptime -p\rkernel thread list\rdemo ping\rdemo params a b\rdevice list\r
'

zephyr_one() {
  local prog="$1" src="$2" exit_ms="$3" regex="$4" extra="$5" input="$6" opt="$7"
  local BUILDS BUILD_LOG; BUILDS=$(builds_file "$LIB"); BUILD_LOG=$(build_log "$LIB")
  if already_built "$LIB" "$prog" "$opt"; then printf '  %-16s %-3s skip (already built)\n' "$prog" "$opt"; return 0; fi
  local work="$CORPUS_ROOT/corpus/build/$LIB/_work/$opt/$prog"
  local bdir="$CORPUS_ROOT/corpus/build/$LIB/$opt" cdir="$CORPUS_ROOT/corpus/counts/$LIB/$opt"
  mkdir -p "$bdir" "$cdir"
  local elf="$bdir/$prog.elf" counts="$cdir/$prog"
  local optcfg=() exitcfg=()
  [ "$opt" = O2 ] && optcfg=(-DCONFIG_SPEED_OPTIMIZATIONS=y)
  [ "$exit_ms" != - ] && exitcfg=(-DSPIKE_EXIT_MS="$exit_ms")
  # shellcheck disable=SC2206
  [ -n "$extra" ] && exitcfg+=($extra)
  rm -rf "$work"
  echo "### $prog $opt" >> "$BUILD_LOG"
  if ! { cmake -GNinja -S "$ZEPHYR_BASE/$src" -B "$work" -DBOARD=$BOARD \
           -DZEPHYR_MODULES="$MOD" -DEXTRA_DTC_OVERLAY_FILE="$MOD/spike.overlay" \
           -DCONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC=100000 "${optcfg[@]}" "${exitcfg[@]}" \
         && ninja -C "$work" -j "$JOBS"; } >> "$BUILD_LOG" 2>&1; then
    echo "  FAIL compile $LIB/$prog/$opt (see $(build_log $LIB))"
    printf '%s\t%s\t%s\t%s\t%s\t\t\t\tCOMPILE_FAIL\t\t\t%s\n' "$LIB" "$prog" "$opt" "$COMMIT" "board=$BOARD" "$(date -u +%FT%TZ)" >> "$BUILDS"
    return 1
  fi
  cp "$work/zephyr/zephyr.elf" "$elf"
  # Record the flags Zephyr really compiled the kernel with.
  local march mabi o flags sha text
  march=$(grep -o -m1 -- '-march=[^ ]*' "$work/build.ninja"); mabi=$(grep -o -m1 -- '-mabi=[^ ]*' "$work/build.ninja")
  o=$(grep -o -m1 -E -- ' -O(s|2|3|z|g|1)( |$)' "$work/build.ninja" | tr -d ' ')
  flags="board=$BOARD $march $mabi $o (zephyr-sdk-1.0.1 gcc $ZCC_VER)"
  sha=$(shasum -a 256 "$elf" | cut -c1-16)
  text=$($SIZE -A "$elf" | awk '$1~/^(\.?text|exceptions|reset|rom_start)$/{s+=$2} END{print s+0}')
  if [ "${STATIC_ONLY:-0}" = 1 ]; then
    printf '  %-16s %-3s static-only text=%s\n' "$prog" "$opt" "$text"
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\tNA\t\t\t%s\n' \
      "$LIB" "$prog" "$opt" "$COMMIT" "$flags" "${elf#$CORPUS_ROOT/}" "$sha" "$text" "$(date -u +%FT%TZ)" >> "$BUILDS"
    return 0
  fi
  local stdout_path="$counts.stdout" exit_code user_insns
  # The commit log goes to fd 3 via --log (fopen'd, so block-buffered: ~10x faster than the
  # unbuffered stderr stream) and through a plain pipeline into counts.awk, so the count tables are
  # complete when the pipeline returns. Program (UART) output goes to the .stdout file.
  exit_code=$( { { timeout "$SPIKE_TIMEOUT" spike --isa=rv32imac --instructions="$SPIKE_MAX_INSNS" --log-commits \
      --log=/dev/fd/3 "$elf" 3>&1 1>"$stdout_path" 2>>"$BUILD_LOG" < <(printf "$input"); echo $? >&4; } \
      | awk -v maxpriv=3 -v out="$counts" -f "$COUNTS_AWK" > /dev/null; } 4>&1 )
  # The image only stops on its own via tohost; anything else (insn cap, timeout) lacks the marker.
  if [ "$exit_code" -eq 0 ] && ! grep -qE -- "$regex" "$stdout_path"; then exit_code=99; fi
  user_insns=$(awk -F'\t' '{s+=$3} END{print s+0}' "$counts.pc.tsv")
  local status="ok"; [ "$exit_code" -eq 0 ] || status="exit=$exit_code"; [ "$exit_code" -eq 99 ] && status="check-fail"
  printf '  %-16s %-3s %-9s text=%-7s insns=%s\n' "$prog" "$opt" "$status" "$text" "$user_insns"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$LIB" "$prog" "$opt" "$COMMIT" "$flags" "${elf#$CORPUS_ROOT/}" "$sha" "$text" "$exit_code" "$user_insns" "${counts#$CORPUS_ROOT/}" "$(date -u +%FT%TZ)" >> "$BUILDS"
}

builds_reset_lib "$LIB"
while IFS='|' read -r prog src exit_ms regex extra input; do
  [ -n "$prog" ] || continue
  [ -z "${ONLY:-}" ] || [[ " $ONLY " == *" $prog "* ]] || continue
  for opt in $OPTS; do zephyr_one "$prog" "$src" "$exit_ms" "$regex" "$extra" "$input" "$opt" < /dev/null; done
done <<< "$SAMPLES"
