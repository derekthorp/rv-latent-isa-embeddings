# ISA extension: encodings for the Track A candidates (week 5)

The new-instruction route of research question 2 needs a real encoding for each frozen candidate
(F15 and F17 in `docs/findings.md`; the exact patterns are in the mapping tables below), emitted by the rewriter (`rewrite/`), executed by the patched Spike
(`spike/`), and decoded by Ibex (week 6). This file records every bit and why it was chosen. The fusion
route uses no new encoding at all; it is listed at the end only to pin down exactly which instruction
pairs the decoder must recognise, so both routes implement the same semantics.

Target: RV32IMC, ilp32, Ibex "small" configuration. All new instructions are 32-bit R-type:

```
 31      25 24   20 19   15 14  12 11    7 6      0
| funct7  |  rs2  |  rs1  |funct3|  rd   | opcode |
```

## A1. Shift-then-add: Zba `sh1add`, `sh2add`, `sh3add` (ratified, no new bits)

| instruction | semantics | opcode | funct3 | funct7 | match / mask |
|---|---|---|---|---|---|
| `sh1add rd,rs1,rs2` | rd = (rs1 << 1) + rs2 | OP `0110011` | `010` | `0010000` | `0x20002033` / `0xfe00707f` |
| `sh2add rd,rs1,rs2` | rd = (rs1 << 2) + rs2 | OP `0110011` | `100` | `0010000` | `0x20004033` / `0xfe00707f` |
| `sh3add rd,rs1,rs2` | rd = (rs1 << 3) + rs2 | OP `0110011` | `110` | `0010000` | `0x20006033` / `0xfe00707f` |

Why no custom encoding: the pattern family (`slli rd,rs1,k ; add rd,rd,rs2`, k in 1..3, either operand
order of the add, in place or to a fresh register) is exactly Zba's shift-add, which is ratified, already
in GCC (`-march=rv32imc_zba`), in Spike (`--isa=rv32imac_zba`), and in Ibex at `c0c0708`
(`rtl/ibex_decoder.sv` lines 552-554 and 1132-1134 decode `{funct7=0010000, funct3=010/100/110}` to
`ALU_SH1ADD/SH2ADD/SH3ADD` whenever `RV32B != RV32BNone`; `RV32BBalanced` is the configuration to use).
Inventing a custom-0 copy would measure the same datapath with a worse toolchain story. It also gives the
cheap "compiler route" comparison for free: GCC with `-march=rv32imc_zba` emits `sh2add` itself.

Mapping from the frozen abstracted patterns (registers are roles, r0 = first seen):

| abstracted pattern | condition on the concrete code | rewrite |
|---|---|---|
| `slli r0,r0,k ; add r0,r0,r1` | `slli X,A,k ; add D,X,B` or `add D,B,X` with D = X, B != X, k in {1,2,3} | `sh{k}add D,A,B` |
| `slli r1,r0,k ; add r1,r1,r2` | same, A != X (fresh shifted register) | `sh{k}add D,A,B` |
| `slli r1,r0,2 ; add r1,r0,r1` | same with B = A | `sh2add D,A,A` |

The condition D = X is what makes the intermediate dead by construction: the shifted value is overwritten
by the add, so no later instruction can read it. B != X excludes `slli x,a,k ; add x,x,x` (that is
`(a << k) * 2`, not a shift-add). Semantics are bit-exact: `slli` discards the high bits and so does the
32-bit add; no flags, no traps, no CSR side effects, so program state after the pair and after the fused
instruction is identical, including on every path out of a trap (neither instruction can trap).

## A2. Indexed loads: custom-0 `lw.idx`, `lbu.idx`

RISC-V has no register-plus-register load; this is the genuinely new instruction of the project.

| instruction | semantics | opcode | funct3 | funct7 | match / mask |
|---|---|---|---|---|---|
| `lw.idx rd,rs1,rs2` | rd = sext32(M[rs1 + rs2][31:0]) | custom-0 `0001011` | `010` | `0000000` | `0x0000200b` / `0xfe00707f` |
| `lbu.idx rd,rs1,rs2` | rd = zext8(M[rs1 + rs2][7:0]) | custom-0 `0001011` | `100` | `0000000` | `0x0000400b` / `0xfe00707f` |

Assembler spelling (binutils `.insn`, no toolchain patch): `.insn r 0x0b, 0x2, 0x0, rd, rs1, rs2` and
`.insn r 0x0b, 0x4, 0x0, rd, rs1, rs2`. The rewriter emits these with the mnemonic in a trailing comment.

Bit-by-bit:

- **opcode[6:0] = `0001011` (custom-0).** The spec reserves custom-0 and custom-1 for non-standard
  extensions and guarantees no future standard extension will take them (custom-2/3 are reserved only for
  RV128 and are "safer" to avoid). custom-0 is the lower of the two and is what the plan names. Nothing in
  Spike `5ef2766`, in GCC 16.1 or in Ibex `c0c0708` uses it: Spike's only custom-opcode instructions
  (`cflush.*`, SYSTEM opcode `1110011`) live in an optional `customext` plugin that is not loaded; the
  Ibex decoder has no case for `0001011` and raises an illegal-instruction exception, which is the week-6
  starting point (unmodified binaries still pass because they never contain this opcode).
- **inst[1:0] = `11`, inst[4:2] != `111`.** 32-bit instruction; not the 48-bit-or-longer escape.
- **funct3[14:12] = the standard LOAD width code.** `010` is `lw` and `100` is `lbu` in the LOAD opcode
  (`0000011`), where funct3[1:0] is the access size (00 byte, 01 half, 10 word) and funct3[2] means
  zero-extend. Reusing the same code means the Ibex load/store unit's `data_type` and `data_sign_ext`
  signals, which are set from `instr[13:12]` and `instr[14]` for ordinary loads, need no new logic for the
  custom opcode: only the address operand selection changes (rs2 instead of the I-immediate). The three
  unused codes `000` (`lb`), `001` (`lh`), `101` (`lhu`) are reserved for the same family and would decode
  identically if ever needed; `011` and `110`/`111` (64-bit `ld`, `lwu`, and the never-valid width) stay
  illegal.
- **funct7[31:25] = `0000000`.** The "indexed load" family. funct7 is the R-type's secondary opcode; `0`
  keeps bit 30 clear, which the base ISA uses to mean the "plain" (non-subtract, non-arithmetic-shift)
  variant of an operation, and leaves all other 127 values of funct7 free. Reserved for the A3 candidates
  if they are built (section A3). The hardware decode of A2 is then `opcode = custom-0 && funct7 = 0`,
  seven bits of funct7 compared to a constant, exactly what Ibex does for every R-type. After week 6,
  A4 widens the family to funct7 = `0000kk0` (a scale in inst[27:26]); bit 25 still separates it from A3.
- **rd, rs1, rs2 in the standard positions.** The usual register-file read ports and write port; nothing
  in the decoder's operand muxing changes. rs1 is the base and rs2 the index purely by convention (the
  add is commutative, so the rewriter orders them as the original `add` had them).

Mapping from the frozen patterns:

| abstracted pattern | condition on the concrete code | rewrite |
|---|---|---|
| `add r0,r0,r1 ; lw r0,0(r0)` | `add X,A,B ; lw D,0(X)` with D = X | `lw.idx D,A,B` |
| `add r2,r0,r1 ; lbu r2,0(r2)` | `add X,A,B ; lbu D,0(X)` with D = X, X not in {A, B} | `lbu.idx D,A,B` |
| `add r0,r0,r1 ; lbu r0,0(r0)` | same, X = A | `lbu.idx D,A,B` |

The offset must be literally 0 (the encoding has no immediate; the encoder-cluster form
`add ; lbu r0,b7(r0)` is not covered). D = X again makes the intermediate dead by construction. The
fresh-register word form `add X,A,B ; lw X,0(X)` with X not in {A, B} is the same instruction and the
rewriter accepts it, but it was not one of the eleven keys the funnel scored (destination placement is a
separate canonical key, F12), so its sites are counted under their own label and reported separately from
the predicted figure.

Semantics are exact for every non-trapping execution: the base ISA `add` wraps modulo 2^32 and so does the
address formation here. The only observable difference is on a trap: after `add X,A,B ; lw X,0(X)` a
faulting load leaves X = A + B visible to the handler, while `lw.idx` leaves X untouched. Under the proxy
kernel the one trap that matters is a misaligned `lw` (pk emulates it in software and skips the
instruction, F3): pk's emulation decodes the trapping instruction with its own opcode table, which does
not know custom-0, so a misaligned `lw.idx` under pk is a fatal "illegal instruction" rather than an
emulated access. Spike raises the same misaligned-load exception for `lw.idx` that it raises for `lw`,
so the condition is detected, not hidden: a program whose add-then-lw ever computed a misaligned address
fails verification visibly instead of producing a different result. `lbu.idx` cannot be misaligned.

## A4 (after week 6). Scaled indexed loads, all widths

Added 2026-11-09 after the held-out candidate scan (F20): `slli k ; add ; lw 0` executes 0.91% of held-out
instructions as a three-instruction chain, of which A1 alone removes one; and GCC's own Zba code generation
leaves exactly the pair `sh{k}add X,I,B ; lw X,0(X)`, which A2 cannot take. One field generalises A2:

| instruction | semantics | funct3 | funct7 | match / mask |
|---|---|---|---|---|
| `lb.idx rd,rs1,rs2,k` | rd = sext8(M[(rs1 << k) + rs2]) | `000` | `0000kk0` | `0x0000000b` / `0xf200707f` |
| `lh.idx rd,rs1,rs2,k` | rd = sext16(M[(rs1 << k) + rs2]) | `001` | `0000kk0` | `0x0000100b` / `0xf200707f` |
| `lw.idx rd,rs1,rs2,k` | rd = M[(rs1 << k) + rs2] | `010` | `0000kk0` | `0x0000200b` / `0xf200707f` |
| `lbu.idx rd,rs1,rs2,k` | rd = zext8(M[(rs1 << k) + rs2]) | `100` | `0000kk0` | `0x0000400b` / `0xf200707f` |
| `lhu.idx rd,rs1,rs2,k` | rd = zext16(M[(rs1 << k) + rs2]) | `101` | `0000kk0` | `0x0000500b` / `0xf200707f` |

Assembler spelling: `.insn r 0x0b, funct3, k << 1, rd, rs1, rs2`; Spike disassembles `lw.idx` (k = 0) and
`lw.idx.s1` .. `lw.idx.s3`. With k = 0 and funct3 `010` / `100` these are exactly the A2 instructions, so every
A2 binary keeps its meaning.

- **The scale in funct7[2:1] (inst[27:26]).** Bit 25 stays 0 so that it alone still separates the
  indexed loads from the A3 "ALU with fixed shift" family (funct7 = `0000001`); funct7[6:3] = 0 leaves bit
  30 clear as in A2. Values with any other funct7 bit set, and funct3 `011` / `110` / `111`, stay illegal
  (Spike and Ibex; the Ibex tests execute them and compare the trap).
- **rs1 is the shifted index, rs2 the base.** The operand order of `sh{k}add rd,rs1,rs2 = (rs1 << k) + rs2`,
  so `sh{k}add X,I,B ; L X,0(X)` maps to `L.idx X,I,B,k` by substitution, and the Ibex address is formed by
  the same adder with the Zba operand pre-shift (the decoder selects `ALU_SH{k}ADD` in place of `ALU_ADD`; no
  new datapath, and the pre-shift exists whenever the indexed loads do). For k = 0 the order is free, as in
  A2.
- **All five widths.** The load/store unit sets size and sign extension from funct3 exactly as for LOAD, so
  `lb`, `lh` and `lhu` cost one comparison each in the decoder. `sh1add ; lhu` (halfword tables) is the main
  user; the unscaled `add ; l{b,h,hu} 0` forms are rare (0.05% in the scan) but free.

Mapping (rewriter pattern `a4`, tried before `a1` and `a2` so the chain is not split):

| concrete code | condition | rewrite |
|---|---|---|
| `slli X,I,k ; add X,X,B ; L X,0(X)` (or `add X,B,X`) | k in 1..3, B != X, D = X | `L.idx X,I,B,k` |
| `sh{k}add X,I,B ; L X,0(X)` | D = X (GCC with -march=..._zba) | `L.idx X,I,B,k` |
| `add X,A,B ; L X,0(X)`, L in lb lh lhu | D = X | `L.idx X,A,B,0` |

The load's destination overwrites X, so every intermediate is dead by construction, as in A1 and A2; the
trap-time difference is A2's (a faulting scaled load leaves X untouched, the chain would have left the
address in X). Fusion is not extended: the chain is three instructions and the fetch-limited detector
already misses pairs (F19).

## A3 (if time). Reserved encodings

| pattern | route | reserved encoding |
|---|---|---|
| `xori r0,r0,-1 ; and r0,r0,r1` | Zbb `andn rd,rs1,rs2` = rs1 & ~rs2 (ratified; Ibex `RV32BBalanced` has it) | OP, funct3 `111`, funct7 `0100000` |
| `srli r1,r0,16 ; add r1,r1,r2` | custom-0 `srh16add rd,rs1,rs2` = (rs1 >> 16) + rs2 | custom-0, funct3 `000`, funct7 `0000001` |
| `slli r0,r0,24 ; or r0,r0,r1` | custom-0 `sl24or rd,rs1,rs2` = (rs1 << 24) \| rs2 | custom-0, funct3 `001`, funct7 `0000001` |
| `slli r1,r0,12 ; srli r1,r1,12` | custom-0 `zext20 rd,rs1` = rs1 & 0xfffff (rs2 = x0) | custom-0, funct3 `010`, funct7 `0000001` |

funct7 = `0000001` marks the "ALU with fixed shift" family so that bit 25 alone separates it from the
indexed loads in a decoder. None of these is implemented in week 5; they are listed so that no later
choice collides with A2.

## Spike (`spike/patches/`)

After week 6 the five A4 instructions replace them (`riscv/insns/l{b,h,w,bu,hu}_idx.h`, masks leaving
inst[27:26] free, address `(RS1 << k) + RS2`). Originally `lw.idx` and `lbu.idx` were added to Spike as ordinary instructions (`riscv/insns/lw_idx.h`,
`riscv/insns/lbu_idx.h`, `DECLARE_INSN` entries with the match/mask values above, a new instruction group
in `riscv/riscv.mk.in`) gated on a new extension flag `Xrvlat` so that an unpatched ISA string still
rejects them: `--isa=rv32imac_zba_xrvlat`. Their implementation is `lw.h` / `lbu.h` with `RS1 + RS2` in
place of `RS1 + insn.i_imm()`, so alignment and page-fault behaviour is inherited bit for bit. Zba is
already in Spike. The patched build is installed in `toolchain/spike-ext`; the unpatched one in
`toolchain/spike` reproduces the corpus count tables.

## Fusion route (no encoding): what the Ibex decoder pairs in week 6

The decoder-fusion route must recognise exactly the concrete-code conditions in the two mapping tables
above (same register equalities, same shift amounts, offset 0) on two consecutive instructions in the
fetch stream, with the first one not a branch target in between (a label between them ends the pair for
the rewriter; the fusion detector sees only the instruction stream and pairs them whenever both are
fetched back to back). Either instruction may be a 16-bit compressed form (`c.slli`, `c.add`, `c.lw` with
offset 0); the detector works on the expanded form. The two routes then save the same instructions on the
same sites, which is what makes the week-7 cost comparison fair.

Week 6 (as built, `ibex/patches/0001-xrvlat.patch`): the fused `add` must have two non-zero source
registers. `add X,x0,B` is a move (`c.mv` expands to it, and GCC prints it as `mv`, which the rewriter
does not match), so without this rule the hardware would fuse `mv X,B ; lw X,0(X)` and cover sites the
rewriter cannot. The remaining differences in reach are structural: fusion also sees newlib, libgcc and
pairs split by a label (reached by fall-through), and it misses pairs whose second half has not been
fetched when the first issues, which includes every pair at a taken-branch target on Ibex's 32-bit fetch
port.

## Notes added by the project review (2026-11-23)

- **A4's basis.** The scaled indexed loads were chosen after a scan of the held-out builds (findings F20, F23);
  F25 gives the ranking on training code, which confirms them and also ranks a store with post-increment
  (`s* rs2,0(rs1) ; addi rs1,rs1,k`: one result, one adder) that was not built.
- **Misaligned accesses.** An indexed load whose access crosses a word boundary is split by the core like any
  load; the second address is `addr + 4`, whatever the scale. (The first RTL shifted it again; fixed.)
- **Faults in a fused pair.** With decoder fusion a faulting `add ; load` pair traps with `mepc` at the `add` and
  nothing written. Re-executing or aborting is equivalent to the unfused pair; skipping the faulting
  instruction (mepc + 4) is not.
