#!/usr/bin/env python3
"""Self-checking test for indexed loads whose access crosses a word boundary (week-7 review).

Ibex splits such a load into two aligned accesses and forms the second address with the ALU. A scaled
indexed load must then add 4 to the first address, not shift it again; the bug was found by review and the
lockstep tests could not see it, because the generator aligns every address and Spike traps on a misaligned
load. This program needs no reference model: for every width that can be misaligned (lh, lhu, lw), every
scale and every byte phase it runs `l*.idx` and the three-instruction chain it replaces at the same address
and counts the results that differ. Output on the simple system: "MISALIGNED PASS <n>" or "FAIL <bad>".
usage: misaligned.py out.S"""
import sys

HDR = """    .option norvc
    .section .vectors, "ax"
vec:
    j trap
    .rept 31
    j trap
    .endr
    .org 0x80
    j start
    .text
start:
    la t0, vec
    ori t0, t0, 1
    csrw mtvec, t0
    la sp, _stack_start
    li s10, 0            # checks done
    li s11, 0            # mismatches
"""
FTR = """done:
    la a0, msg_pass
    beqz s11, 1f
    la a0, msg_fail
1:  li t0, 0x20000
2:  lbu t1, 0(a0)
    beqz t1, 3f
    sw t1, 0(t0)
    addi a0, a0, 1
    j 2b
3:  mv a0, s10
    beqz s11, 4f
    mv a0, s11
4:  li t2, 28            # print a0 as 8 hex digits
5:  srl t1, a0, t2
    andi t1, t1, 15
    la t3, hexd
    add t3, t3, t1
    lbu t1, 0(t3)
    sw t1, 0(t0)
    addi t2, t2, -4
    bgez t2, 5b
    li t1, 10
    sw t1, 0(t0)
    li t0, 0x20008
    li t1, 1
    sw t1, 0(t0)
6:  j 6b
trap:                    # any trap is a failure: count it and finish
    addi s11, s11, 1
    j done
    .data
msg_pass: .asciz "MISALIGNED PASS "
msg_fail: .asciz "MISALIGNED FAIL "
hexd: .ascii "0123456789abcdef"
    .balign 4
buf:
"""

def main():
    out = [HDR]
    n = 0
    for name, f3 in (("lh", 1), ("lhu", 5), ("lw", 2)):
        for k in range(4):
            for phase in (1, 2, 3):
                for idx in (3, 5, -2):
                    off = 64 + phase                      # final address buf + 64 + phase (+4 per case below)
                    out.append(f"    la a0, buf\n    li a1, {idx}\n    li t0, {off + 4 * (n % 8) - (idx << k)}\n    add a0, a0, t0")
                    out.append(f"    .insn r 0x0b, {f3}, {k << 1}, a2, a1, a0      # {name}.idx.s{k}, phase {phase}")
                    out.append(f"    slli a3, a1, {k}\n    add a3, a3, a0\n    {name} a4, 0(a3)")
                    out.append("    addi s10, s10, 1\n    beq a2, a4, 1f\n    addi s11, s11, 1\n1:")
                    n += 1
    out.append(FTR)
    out.append("\n".join(f"    .word 0x{(0x9d2c5680 * (i + 1) + 0x01234567 * i) & 0xffffffff:08x}" for i in range(64)))
    open(sys.argv[1], "w").write("\n".join(out) + "\n")

if __name__ == "__main__":
    main()
