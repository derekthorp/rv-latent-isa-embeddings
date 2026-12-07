#!/usr/bin/env python3
"""Generate a random directed test for the rv-latent-isa Ibex changes (week 6).

The program runs unchanged on Spike and on the Ibex simple system (same ELF, Ibex's link.ld; tohost is
SIM_CTRL, so the final store stops both). ibex/test/compare_trace.py then walks Ibex's instruction trace
against Spike's commit log from the label body_start to end_test.

Body: random blocks of
  - fusable pairs of both frozen families (docs/isa_ext.md), every operand-order / compressed variant;
  - near misses that must NOT fuse (wrong shift amount, add X,X,X, other destination, load offset != 0,
    signed or half-word loads, base register != X, x0 destination);
  - filler ALU ops, forward branches that land on a pair, short loops around a pair, and c.nop padding
    so that pairs start at every halfword alignment and FIFO fill level;
  - with --ext: explicit Zba sh{1,2,3}add and custom-0 indexed loads, every width l{b,h,w,bu,hu}.idx at every
    scale k = 0..3 (address (rs1 << k) + rs2, A4) (only for Spike --isa=..._zba_xrvlat and Ibex Xrvlat 3 / 7);
  - in every mode: encodings next to the indexed-load family that must trap everywhere (funct7 bit 25,
    funct7[6:3] != 0, funct3 011 / 110 / 111);
  - with --neg: the explicit instructions in a configuration that must reject them; the exception handler
    records mcause / mtval / mepc in t4..t6 and skips the instruction, so the trap is compared too.
With --irq the program arms the simple system's timer on Ibex only (marchid 22): the handler re-arms it
with a pseudo-random delay, so interrupts land at every point of the instruction stream, including
between and on the two halves of fused pairs. The handler preserves all registers; the checker drops
its trace lines (PC range irq_handler..irq_handler_end).
"""
import argparse
import random

REGS = [r for r in range(1, 32) if r != 2]          # everything but sp
CREGS = list(range(8, 16))                           # registers c.lw can name
BUF_WORDS = 128


def x(r):
    return f"x{r}"


class Gen:
    def __init__(self, seed, ext, neg, irq, nblocks):
        self.r = random.Random(seed)
        self.ext, self.neg, self.irq, self.nblocks = ext, neg, irq, nblocks
        self.out = []
        self.lab = 0
        self.regs = REGS if not neg else [r for r in REGS if r not in (29, 30, 31)]  # t4..t6 for the handler

    def e(self, s):
        # The body is assembled under .option rvc so that explicit c.* forms are accepted; every other
        # instruction is pinned to its 32-bit form, so the generator alone decides what is compressed.
        if s.startswith("c.") or s.startswith("."):
            self.out.append("    " + s)
        else:
            self.out.append(f"    .option push; .option norvc; {s}; .option pop" if "#" not in s else
                            f"    .option push; .option norvc; {s.split('#')[0].strip()}; .option pop  #{s.split('#', 1)[1]}")

    def label(self):
        self.lab += 1
        return f"L{self.lab}"

    def reg(self, exclude=()):
        return self.r.choice([r for r in self.regs if r not in exclude])

    def creg(self, exclude=()):
        return self.r.choice([r for r in CREGS if r not in exclude and r in self.regs])

    def pad(self):
        if self.r.random() < 0.5:
            self.e("c.nop")

    def rand_imm(self):
        return self.r.choice([self.r.randrange(-2048, 2048), self.r.getrandbits(32) - (1 << 31)])

    # ---- address setup: A + B = buf + off, off aligned for words
    def addr_setup(self, a, b, word):
        off = 4 * self.r.randrange(BUF_WORDS) if word else self.r.randrange(4 * BUF_WORDS)
        r1 = self.r.randrange(-2048, 2048)
        self.e(f"la {x(a)}, buf")
        self.e(f"addi {x(a)}, {x(a)}, {r1}")
        self.e(f"li {x(b)}, {off - r1}")

    # ---- fusable shift-add: slli X,A,k ; add X,X,B | add X,B,X
    def shadd_pair(self, near=False):
        k = self.r.choice([1, 2, 3])
        xx = self.reg()
        a = xx if self.r.random() < 0.5 else self.reg()
        b = self.reg(exclude=(xx,))
        form = self.r.choice(["xb", "bx"])
        miss = None
        if near:
            miss = self.r.choice(["k", "xxx", "dest", "noX", "x0"])
            if miss == "k":
                k = self.r.choice([0, 4, 5, 13, 31])
            elif miss == "x0":
                xx = 0
        self.pad()
        if xx != 0 and xx == a and 1 <= k <= 31 and self.r.random() < 0.5:
            self.e(f"c.slli {x(xx)}, {k}")
        else:
            self.e(f"slli {x(xx)}, {x(a)}, {k}")
        if miss == "xxx":
            self.e(f"add {x(xx)}, {x(xx)}, {x(xx)}")
        elif miss == "dest":
            d = self.reg(exclude=(xx,))
            self.e(f"add {x(d)}, {x(xx)}, {x(b)}")
        elif miss == "noX":
            c = self.reg(exclude=(xx,))
            self.e(f"add {x(xx)}, {x(c)}, {x(b)}")
        elif form == "xb" and xx != 0 and self.r.random() < 0.5:
            self.e(f"c.add {x(xx)}, {x(b)}")
        elif form == "xb":
            self.e(f"add {x(xx)}, {x(xx)}, {x(b)}")
        else:
            self.e(f"add {x(xx)}, {x(b)}, {x(xx)}")

    # ---- fusable indexed load: add X,A,B ; lw/lbu X,0(X)
    def idx_pair(self, near=False):
        word = self.r.random() < 0.6
        a = self.reg()
        b = self.reg(exclude=(a,))
        xx = self.r.choice([a, b, self.reg(exclude=(a, b))])
        if word and self.r.random() < 0.4:            # make c.lw possible
            a = self.creg()
            b = self.reg(exclude=(a,))
            xx = a
        miss = self.r.choice(["off", "dest", "base", "lb", "lh", "x0"]) if near else None
        self.addr_setup(a, b, word or miss in ("lh",))
        self.pad()
        if miss == "x0":
            # add x0 is a hint; the load reads through a valid pointer to buf
            self.e(f"la {x(a)}, buf")
            self.e(f"add x0, {x(a)}, {x(b)}")
            self.e(f"lw {x(self.reg())}, 0({x(a)})" if word else f"lbu {x(self.reg())}, 0({x(a)})")
            return
        if xx == a and self.r.random() < 0.5:
            self.e(f"c.add {x(xx)}, {x(b)}")
        elif xx == b and self.r.random() < 0.3:
            self.e(f"c.add {x(xx)}, {x(a)}")
        else:
            self.e(f"add {x(xx)}, {x(a)}, {x(b)}")
        op = "lw" if word else "lbu"
        if miss == "off":
            self.e(f"{op} {x(xx)}, {self.r.choice([4, 8]) if word else 1}({x(xx)})")
        elif miss == "dest":
            self.e(f"{op} {x(self.reg(exclude=(xx,)))}, 0({x(xx)})")
        elif miss == "base":
            # load through a different, valid base register: point it at buf
            other = self.reg(exclude=(xx,))
            self.e(f"la {x(other)}, buf")
            self.e(f"{op} {x(xx)}, 0({x(other)})")
        elif miss == "lb":
            self.e(f"lb {x(xx)}, 0({x(xx)})")
        elif miss == "lh":
            self.e(f"lh {x(xx)}, 0({x(xx)})")
        elif word and xx in CREGS and self.r.random() < 0.5:
            self.e(f"c.lw {x(xx)}, 0({x(xx)})")
        else:
            self.e(f"{op} {x(xx)}, 0({x(xx)})")

    def filler(self):
        for _ in range(self.r.randrange(0, 4)):
            d, s1, s2 = self.reg(), self.reg(), self.reg()
            c = self.r.randrange(8)
            if c == 0:
                self.e(f"addi {x(d)}, {x(s1)}, {self.r.randrange(-2048, 2048)}")
            elif c == 1:
                self.e(f"xor {x(d)}, {x(s1)}, {x(s2)}")
            elif c == 2:
                self.e(f"srli {x(d)}, {x(s1)}, {self.r.randrange(32)}")
            elif c == 3:
                self.e(f"mul {x(d)}, {x(s1)}, {x(s2)}")
            elif c == 4:
                self.e(f"sub {x(d)}, {x(s1)}, {x(s2)}")
            elif c == 5:
                self.e(f"c.mv {x(d)}, {x(s1)}")
            elif c == 6:
                self.e(f"li {x(d)}, {self.rand_imm()}")
            else:
                # store into the scratch area (compared as memory writes)
                p = self.reg(exclude=(s1,))
                self.e(f"la {x(p)}, scratch")
                self.e(f"sw {x(s1)}, {4 * self.r.randrange(16)}({x(p)})")

    def scaled_idx(self):
        """l*.idx d, i, b, k with (i << k) + b = buf + off, off aligned to the width; i may be negative."""
        w, f3, size = self.r.choice([("lb", 0, 1), ("lh", 1, 2), ("lw", 2, 4), ("lbu", 4, 1), ("lhu", 5, 2)])
        k = self.r.randrange(4)
        i = self.reg(); b = self.reg(exclude=(i,)); t = self.reg(exclude=(i, b))
        off = size * self.r.randrange(4 * BUF_WORDS // size)
        iv = self.r.randrange(-40, 40)
        self.e(f"li {x(i)}, {iv}")
        self.e(f"la {x(b)}, buf")
        self.e(f"li {x(t)}, {off - (iv << k)}")
        self.e(f"add {x(b)}, {x(b)}, {x(t)}")
        d = self.r.choice([self.reg(), i, b, 0, 0])      # 0: x0 destination (the access still happens)
        self.pad()
        self.e(f".insn r 0x0b, {f3}, {k << 1}, {x(d)}, {x(i)}, {x(b)}  # {w}.idx" + (f".s{k}" if k else ""))
        # What follows the load with no instruction between (week-7 review: the 3-stage pipeline's load-use and
        # back-to-back cases were not being generated).
        follow = self.r.randrange(6)
        if follow == 0 and d not in (i, b):               # back-to-back indexed loads, operands intact
            d2 = self.r.choice([self.reg(exclude=(i, b)), 0])
            self.e(f".insn r 0x0b, {f3}, {k << 1}, {x(d2)}, {x(i)}, {x(b)}  # back to back")
        elif follow == 1 and d != 0:                      # ALU use of the loaded value
            self.e(f"add {x(self.reg())}, {x(d)}, {x(d)}")
        elif follow == 2 and d != 0:                      # sh{k}add on the loaded value
            self.e(f"sh{self.r.choice([1, 2, 3])}add {x(self.reg())}, {x(d)}, {x(d)}")
        elif follow == 3 and d != 0:                      # branch on the loaded value
            lab = self.label()
            self.e(f"beqz {x(d)}, {lab}"); self.e("nop"); self.out.append(f"{lab}:")

    def explicit(self):
        c = self.r.randrange(5)
        if c >= 3:
            self.scaled_idx()
        elif c == 0:
            k = self.r.choice([1, 2, 3])
            self.e(f"sh{k}add {x(self.reg())}, {x(self.reg())}, {x(self.reg())}")
        else:
            word = c == 1
            a = self.reg()
            b = self.reg(exclude=(a,))
            self.addr_setup(a, b, word)
            d = self.reg()
            self.e(f".insn r 0x0b, {0x2 if word else 0x4}, 0x0, {x(d)}, {x(a)}, {x(b)}  # "
                   f"{'lw' if word else 'lbu'}.idx")

    def corner(self):
        """Cases the pair generators do not reach (from the week-6 review)."""
        c = self.r.randrange(10)
        k = self.r.choice([1, 2, 3])
        xx = self.reg(); a = self.reg(); b = self.reg(exclude=(xx,))
        if c == 0:      # right shape, wrong second opcode
            op = self.r.choice(["sub", "or", "and", "xor", "mul", "sll", "slt"])
            self.e(f"slli {x(xx)}, {x(a)}, {k}"); self.e(f"{op} {x(xx)}, {x(xx)}, {x(b)}")
        elif c == 1:    # wrong first opcode
            op = self.r.choice(["srli", "srai", "slti", "xori", "addi"])
            self.e(f"{op} {x(xx)}, {x(a)}, {k}"); self.e(f"add {x(xx)}, {x(xx)}, {x(b)}")
        elif c == 2:    # A = B: slli X,A,k ; add X,X,A  (fuses to sh{k}add X,A,A)
            a = self.reg(exclude=(xx,))
            self.e(f"slli {x(xx)}, {x(a)}, {k}"); self.e(f"add {x(xx)}, {x(xx)}, {x(a)}")
        elif c == 3:    # x0 operands: A = x0 fuses; B = x0 (a move) and mv X,B ; lw X,0(X) must not
            v = self.r.randrange(3)
            if v == 0:
                self.e(f"slli {x(xx)}, x0, {k}"); self.e(f"add {x(xx)}, {x(xx)}, {x(b)}")
            elif v == 1:
                self.e(f"slli {x(xx)}, {x(a)}, {k}"); self.e(f"add {x(xx)}, {x(xx)}, x0")
            else:
                self.e(f"la {x(b)}, buf"); self.e(f"addi {x(b)}, {x(b)}, {4 * self.r.randrange(BUF_WORDS)}")
                if xx in CREGS and self.r.random() < 0.5:
                    self.e(f"c.mv {x(xx)}, {x(b)}"); self.e(f"c.lw {x(xx)}, 0({x(xx)})")
                else:
                    self.e(f"add {x(xx)}, x0, {x(b)}"); self.e(f"lw {x(xx)}, 0({x(xx)})")
        elif c == 4:    # chain slli X,A,2 ; add X,X,B ; lw X,0(X) with X+... a valid word address
            a = self.reg(exclude=(xx,)); b = self.reg(exclude=(xx, a))
            self.e(f"li {x(a)}, {self.r.randrange(BUF_WORDS)}")
            self.e(f"la {x(b)}, buf")
            self.e(f"slli {x(xx)}, {x(a)}, 2"); self.e(f"add {x(xx)}, {x(xx)}, {x(b)}")
            self.e(f"lw {x(xx)}, 0({x(xx)})")
        elif c == 5:    # add then store / add then a non-load
            self.e(f"la {x(a)}, scratch"); self.e(f"li {x(b)}, {4 * self.r.randrange(16)}")
            self.e(f"add {x(xx)}, {x(a)}, {x(b)}")
            self.e(self.r.choice([f"sw {x(xx)}, 0({x(xx)})", f"addi {x(xx)}, {x(xx)}, 1"]))
        elif c == 6:    # addi (not add) before a load through X
            self.e(f"la {x(xx)}, buf")
            self.e(f"addi {x(xx)}, {x(xx)}, {4 * self.r.randrange(BUF_WORDS)}")
            self.e(f"lw {x(xx)}, 0({x(xx)})")
        elif c == 7:    # A = B in the indexed load: add X,A,A ; lbu X,0(X), 2A inside buf
            a = self.reg(exclude=(xx,))
            self.e(f"la {x(a)}, buf"); self.e(f"addi {x(a)}, {x(a)}, {2 * self.r.randrange(BUF_WORDS)}")
            self.e(f"srli {x(a)}, {x(a)}, 1")
            self.e(f"andi {x(xx)}, {x(a)}, 0")  # keep X defined; the pair below overwrites it
            self.e(f"add {x(xx)}, {x(a)}, {x(a)}"); self.e(f"lbu {x(xx)}, 0({x(xx)})")
        elif c == 9:    # encodings next to the indexed-load family: illegal in every configuration
            f3, f7 = self.r.choice([(2, 0b0000001), (4, 0b0000011), (2, 0b0010000), (5, 0b1000000), (1, 0b0100110),
                                    (3, 0), (6, 0), (7, 0b0000100), (3, 0b0000110)])
            a = self.reg(); b = self.reg()
            self.e(f"la {x(a)}, buf"); self.e(f"li {x(b)}, 0")
            self.e(f".insn r 0x0b, {f3}, {f7}, {x(self.reg())}, {x(a)}, {x(b)}  # must trap")
        else:           # branch into the second instruction: the add runs once alone, once paired
            cnt = self.reg(exclude=(xx, a, b))
            top, mid = self.label(), self.label()
            self.e(f"li {x(cnt)}, 2")
            self.e(f"j {mid}")
            self.out.append(f"{top}:")
            self.e(f"slli {x(xx)}, {x(a)}, {k}")
            self.out.append(f"{mid}:")
            self.e(f"add {x(xx)}, {x(xx)}, {x(b)}")
            self.e(f"addi {x(cnt)}, {x(cnt)}, -1")
            self.e(f"bnez {x(cnt)}, {top}")

    def pair(self):
        near = self.r.random() < 0.3
        (self.shadd_pair if self.r.random() < 0.5 else self.idx_pair)(near)

    def block(self):
        c = self.r.random()
        if (self.ext or self.neg) and c < 0.3:
            self.explicit()
        elif c < 0.55:
            self.pair()
        elif c < 0.7:
            # forward branch that lands on a pair (the FIFO restarts at the target)
            l = self.label()
            self.e(f"j {l}")
            self.e("nop")
            self.out.append(f"{l}:")
            self.pair()
        elif c < 0.72:
            self.corner()
        elif c < 0.8:
            # short loop around a pair; the counter register is kept out of the body
            cnt = self.reg()
            l = self.label()
            saved = self.regs
            self.regs = [r for r in saved if r != cnt]
            self.e(f"li {x(cnt)}, {self.r.randrange(2, 6)}")
            self.out.append(f"{l}:")
            self.pair()
            self.filler()
            self.e(f"addi {x(cnt)}, {x(cnt)}, -1")
            self.e(f"bnez {x(cnt)}, {l}")
            self.regs = saved
        else:
            self.filler()

    def program(self):
        body = []
        self.out = body
        for r in self.regs:
            self.e(f"li {x(r)}, {self.r.getrandbits(32) - (1 << 31)}")
        for _ in range(self.nblocks):
            self.block()
        data = [f"    .word {self.r.getrandbits(32):#010x}" for _ in range(BUF_WORDS + 4)]
        return HEADER.format(irq=int(self.irq), lfsr=self.r.getrandbits(31) | 1) + "\n".join(body) + \
            FOOTER + "\n".join(data) + "\n"


HEADER = """# generated by ibex/test/gen_fuse_test.py; do not edit
    .option norvc
    .section .vectors, "ax"
vec:
    j exc_handler               # 0: exceptions (mtvec is vectored, base = vec)
    .rept 6
    j unexpected
    .endr
    j irq_handler               # 7: machine timer interrupt
    .rept 24
    j unexpected
    .endr
    .org 0x80
    j start

    .text
start:
    la t0, vec
    ori t0, t0, 1
    csrw mtvec, t0
    la sp, _stack_start
    # timer interrupts on Ibex only (marchid 22); Spike has no device at 0x30000 and never takes one
    li t0, {irq}
    beqz t0, 1f
    csrr t0, marchid
    li t1, 22
    bne t0, t1, 1f
    li t0, 0x30000
    sw zero, 12(t0)             # mtimecmph = 0
    lw t1, 0(t0)
    addi t1, t1, 40
    sw t1, 8(t0)                # mtimecmp = mtime + 40
    li t0, 0x80
    csrs mie, t0                # MTIE
    csrsi mstatus, 8            # MIE
1:
    .option rvc
    .globl body_start
body_start:
"""

FOOTER = """
    .option norvc
    .globl end_test
end_test:
    li t0, 0x20008
    li t1, 1
    sw t1, 0(t0)                # SIM_CTRL halt on Ibex, tohost exit 0 on Spike
2:  j 2b

unexpected:
    j unexpected

    .balign 4
exc_handler:                    # record the trap in t4..t6 and skip the (32-bit) instruction
    csrr t6, mcause
    csrr t5, mtval
    csrr t4, mepc
    addi t4, t4, 4
    csrw mepc, t4
    mret

    .balign 4
    .globl irq_handler
irq_handler:                    # re-arm the timer with a pseudo-random delay; preserves all registers
    csrw mscratch, t0
    la t0, irq_save
    sw t1, 0(t0)
    sw t2, 4(t0)
    lw t1, 8(t0)                # lfsr state
    srli t2, t1, 1
    andi t1, t1, 1
    neg t1, t1
    li t0, 0x80200003
    and t1, t1, t0
    xor t1, t1, t2
    la t0, irq_save
    sw t1, 8(t0)
    andi t1, t1, 63
    addi t1, t1, 12             # 12..75 cycles
    li t0, 0x30000
    lw t2, 0(t0)
    add t2, t2, t1
    sw t2, 8(t0)
    la t0, irq_save
    lw t1, 0(t0)
    lw t2, 4(t0)
    csrr t0, mscratch
    mret
    .globl irq_handler_end
irq_handler_end:
    nop

    .data
    .balign 4
irq_save:
    .word 0, 0, {lfsr}
scratch:
    .space 64
buf:
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--blocks", type=int, default=400)
    ap.add_argument("--ext", action="store_true", help="explicit sh{k}add / lw.idx / lbu.idx (must execute)")
    ap.add_argument("--neg", action="store_true", help="explicit instructions in a config that must trap")
    ap.add_argument("--irq", action="store_true", help="random timer interrupts on Ibex")
    ap.add_argument("-o", required=True)
    a = ap.parse_args()
    g = Gen(a.seed, a.ext, a.neg, a.irq, a.blocks)
    src = g.program()
    # FOOTER is a plain string with one format field; fill the lfsr seed there
    src = src.replace("{lfsr}", str(random.Random(a.seed + 1).getrandbits(31) | 1))
    open(a.o, "w").write(src)


if __name__ == "__main__":
    main()
