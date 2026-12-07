/* Bare-metal entry for Spike: set gp/sp, zero .bss, point mtvec at the FreeRTOS trap handler, call main. */
    .section .text.init, "ax"
    .globl _start
_start:
    .option push
    .option norelax
    la gp, __global_pointer$
    .option pop
    la sp, __stack_top
    csrw mie, zero                  /* no interrupts until the scheduler enables them */
    csrci mstatus, 8
    la t0, freertos_risc_v_trap_handler
    csrw mtvec, t0                  /* direct mode (handler is 4-byte aligned) */
    la t0, __bss_start
    la t1, __bss_end
1:  bgeu t0, t1, 2f
    sw zero, 0(t0)
    addi t0, t0, 4
    j 1b
2:  call main
    call htif_exit                  /* a0 = main's return value */
3:  j 3b
