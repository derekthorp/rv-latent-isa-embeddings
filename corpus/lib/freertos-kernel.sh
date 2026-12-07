#!/usr/bin/env bash
# FreeRTOS kernel (V11.x) on bare-metal Spike: one ELF per test program in corpus/lib/freertos-kernel/*.c
# (every file there except the shared glue). Each image boots in M mode at 0x80000000 (start.S, link.ld),
# runs the kernel's GCC/RISC-V port with the tick driven by the CLINT mtime/mtimecmp, and a checker task
# exits through HTIF tohost with 0 on pass. BARE=1, so counts include M-mode kernel and trap code.
#
# -march=rv32imc_zicsr is appended after the common -march=rv32imc: the port and kernel critical sections
# use csr* instructions in inline asm, which binutils rejects without Zicsr. GCC never emits CSR
# instructions on its own, so code generation is otherwise identical to rv32imc.
source "$(dirname "$0")/../common.sh"
LIB=freertos-kernel
SRC="$CORPUS_ROOT/third_party/$LIB"
GLUE="$CORPUS_ROOT/corpus/lib/$LIB"
COMMIT=$(git -C "$SRC" rev-parse HEAD)
PORT="$SRC/portable/GCC/RISC-V"
KERNEL_SRCS=("$SRC"/tasks.c "$SRC"/list.c "$SRC"/queue.c "$SRC"/timers.c "$SRC"/event_groups.c
             "$SRC"/stream_buffer.c "$SRC"/portable/MemMang/heap_4.c "$PORT"/port.c "$PORT"/portASM.S)
GLUE_SRCS=("$GLUE"/start.S "$GLUE"/htif.c "$GLUE"/rtos_glue.c)
EXTRA=(-march=rv32imc_zicsr -nostartfiles -T "$GLUE/link.ld" -mcmodel=medany -Wl,--no-warn-rwx-segments
       -I"$GLUE" -I"$SRC/include" -I"$PORT" -I"$PORT/chip_specific_extensions/RISCV_MTIME_CLINT_no_extensions")
PROGS=(queue_pingpong mutex_inherit sw_timers task_notify stream_msgbuf event_groups heap_churn)
builds_reset_lib "$LIB"
for prog in "${PROGS[@]}"; do
  for opt in $OPTS; do
    BARE=1 CHECK_CMD="grep -q '^$prog: PASS\$' \"\$STDOUT_PATH\"" \
      build_one "$LIB" "$prog" "$opt" "$COMMIT" "${EXTRA[@]}" "${GLUE_SRCS[@]}" "$GLUE/$prog.c" "${KERNEL_SRCS[@]}"
  done
done
