/* Bare-metal start-up for Embench-IoT on the Ibex simple system (week 6).
   Same job as Ibex's examples/sw/simple_system/common/crt0.S, plus: gp is set (the corpus builds link
   with a global pointer, so the linker relaxes the same data accesses), main's return code goes to
   embench_report() (boardsupport.c), and any trap prints its cause and halts instead of looping. */
    .section .vectors, "ax"
    .option norvc
    .org 0x00
    .rept 32
    jal x0, trap_handler
    .endr
    .org 0x80
    jal x0, reset_handler

    .section .text.crt0, "ax"
reset_handler:
    .option push
    .option norelax
    la gp, __global_pointer$
    .option pop
    la sp, _stack_start
    la t0, _bss_start
    la t1, _bss_end
1:  bgeu t0, t1, 2f
    sw zero, 0(t0)
    addi t0, t0, 4
    j 1b
2:  li a0, 0
    li a1, 0
    call main
    call embench_report
    j sim_halt_now

trap_handler:
    csrr a0, mcause
    csrr a1, mepc
    csrr a2, mtval
    call embench_trap

    .globl sim_halt_now
sim_halt_now:
    li t0, 0x20008            /* SIM_CTRL_CTRL: stop the simulation */
    li t1, 1
    sw t1, 0(t0)
3:  wfi
    j 3b
