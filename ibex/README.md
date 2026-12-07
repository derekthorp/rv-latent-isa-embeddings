# Ibex simple system (Verilator)

Cycle-accurate baseline for weeks 6-7: lowRISC Ibex in its Verilator "simple system", running
hello_test, CoreMark and (week 6) Embench-IoT built with our rv32imc toolchain. Ibex itself stays
unmodified in `third_party/ibex`; the week-6 RTL changes are a patch (`patches/`) applied to a worktree,
`third_party/ibex-xrvlat`, so the unmodified core remains the reference.

- Ibex: https://github.com/lowRISC/ibex.git @ `c0c07085791e4d16a0f2d9a753b2fb79d72e5ffa`
  (2026-10-27, "[credits] Add Microsoft employees to credits"), shallow clone.
- CoreMark: `third_party/coremark` @ `1f483d5b8316753a742cbf5590caf5bd0a4e4777` (same commit as the
  corpus, `corpus/manifest.tsv`).
- Verilator 4.210 (the version Ibex CI pins in `ci/vars.env`), built from source into
  `toolchain/verilator/v4.210`. FuseSoC 2.4.3 + Edalize 0.6.8 in `toolchain/ibex-venv`.
- Compiler: `toolchain/rv32imc/bin/riscv32-unknown-elf-gcc` (GCC 16.1.0).

## Commands

```sh
ibex/setup.sh       # once: Ibex clone, brew libelf/autoconf/bison/verilator, Verilator 4.210, venv
ibex/build-sim.sh   # Verilator model -> ibex/build/sim-small/.../Vibex_simple_system (~50 s clean)
ibex/build-sw.sh    # hello_test.elf, coremark.elf -> ibex/build/sw/ (OPT=-O2, 20 iterations by default)
ibex/run.sh build/sw/hello_test.elf
ibex/run.sh build/sw/coremark.elf          # ~8 s wall clock
TRACE=1 ibex/run.sh build/sw/hello_test.elf  # also writes trace_core_00000000.log
```

`run.sh` runs in `ibex/build/run/<config>/<prog>/` and prints the program's stdout
(`ibex_simple_system.log`) followed by the simulator's statistics and counters
(`ibex_simple_system_pcount.csv`). The ELF is loaded directly (`--meminit=ram,<elf>`), so no
`srec_cat`/vmem step is needed. The instruction tracer is off unless `TRACE=1`
(`+ibex_tracer_enable=0`).

## Configuration

`IBEX_CONFIG=small` from `third_party/ibex/ibex_configs.yaml`: RV32I base, RV32E=0,
RV32M=`RV32MFast` (3-cycle multiply, 4 for mulh), RV32B=`RV32BNone`, RV32ZC=`RV32Zca` (plain C),
RegFileFF, 2-stage pipeline (WritebackStage=0, BranchTargetALU=0), no ICache, no branch predictor,
PMPEnable=0, SecureIbex=0. On top of it `build-sim.sh` sets `MHPMCounterNum=10` so the event
counters (mhpmcounter3..12) exist; they do not change timing. `IBEX_EXTRA_OPTS=` drops that,
extra `--Param=value` arguments to `build-sim.sh` override anything.

Software flags: `-march=rv32imc_zicsr -mabi=ilp32`, i.e. the corpus target plus Zicsr. GCC 14+
rejects `csrr`/`csrw` without Zicsr, and the simple-system runtime uses them; Zicsr changes no
code generation (same precedent as `corpus/lib/freertos-kernel.sh`). Remaining flags follow Ibex's
`common.mk`: `-static -mcmodel=medany -nostdlib -nostartfiles -ffreestanding`, linked with
`examples/sw/simple_system/common/{crt0.S,link.ld}`. hello_test uses `-Os` (as Ibex does);
CoreMark uses `$OPT` (default `-O2`).

## CoreMark port

`sw/coremark/` is Ibex's own port (`examples/sw/benchmarks/coremark/ibex`) copied and built against
upstream EEMBC sources instead of Ibex's vendored, modified copy. `start_time` zeroes and enables
the counters, `stop_time` reads `mcycle` and inhibits them, so every counter covers exactly the
timed region (`ITERATIONS` iterations). `ee_printf` writes through the simple system's
`putchar` (0x20000); `barebones/cvt.c` provides `%f`. The only change to the port is that
`portable_fini` prints `mcycle`/`minstret` for the timed region explicitly. Build flags:
`-DPERFORMANCE_RUN=1 -DITERATIONS=20 -DTOTAL_DATA_SIZE=2000 -DMAIN_HAS_NOARGC=1`.

"Total time (secs)" assumes `CLOCKS_PER_SEC=500000` (Ibex's port), so it and the
"Correct operation validated" / "Errors detected" line are meaningless here. Correctness is the
CRC lines: list 0xe714, matrix 0x1fd7, state 0x8e3a (performance seeds; seedcrc 0xe9f5; crcfinal
depends on ITERATIONS: 0xfcaf for 10, 0x4983 for 20).

## Results (config small + MHPMCounterNum=10, Verilator 4.210)

Cycle count = `mcycle` difference across the timed region, as printed by the port
("Ibex mcycle (timed region)", also "Total ticks"). The simulator's own end-of-run
"Cycles" counter reads the same CSR after the program inhibits it and is 8 cycles higher
(the instructions between the `mcycle` read and the inhibit write).

| program | flags | iterations | cycles (mcycle) | instret | CPI | CoreMark/MHz | CRCs |
|---|---|---|---|---|---|---|---|
| hello_test | -Os | - | 477 | 261 | 1.83 | - | - |
| coremark | -O2 | 20 | 9,008,951 | 5,697,224 | 1.58 | 2.220 | ok |
| coremark | -Os | 20 | 11,360,280 | 7,165,390 | 1.59 | 1.761 | ok |

hello_test's counters cover its print section only (it inhibits them before the tick loop);
whole-run it is 13,255 simulated cycles. CoreMark event counters at -O2: LSU busy 1,377,409,
fetch wait 813,569, loads 1,094,026, stores 283,383, jumps 127,081, branches 1,054,169 (617,835
taken), compressed 3,071,151, multiply wait 375,840, divide wait 0. Full outputs:
`results/*.txt`. Simulation speed is about 1.2 MHz with the tracer off (CoreMark -O2, 20
iterations: 7.5 s wall clock on an Apple-silicon Mac).

## macOS workarounds (no changes to Ibex or Verilator)

- Homebrew Verilator 5.052 fails the build: Ibex's `ibex_simple_system.core` passes `-Wall`, and
  5.x reports `UNOPTFLAT` (circular logic through `id_stage_i.en_wb_o`) as a fatal warning.
  Hence 4.210 from source, which is what Ibex CI uses.
- libelf: `brew install libelf`; `env.sh` exports `CPATH`/`LIBRARY_PATH` for its headers
  (`/opt/homebrew/include/libelf` and `/opt/homebrew/include`) and library.
- macOS `ar` does not accept `@response` files, which Verilator 4.210's `verilated.mk` uses to
  build `V*__ALL.a`. `tools/ar` expands them and calls `/usr/bin/ar`; `env.sh` passes it to every
  sub-make via `MAKEFLAGS="AR=..."`.
- No patches to Ibex were needed for the baseline. The week-6 extensions are in `patches/`, below.

## Week 6: the Track A instructions and decoder fusion in RTL

`patches/0001-xrvlat.patch` (17 files, about 320 lines) adds one parameter, `Xrvlat`, a bit mask
(`ibex_pkg::XrvlatZba = 1`, `XrvlatIdx = 2`, `XrvlatFuse = 4`), plumbed from `ibex_simple_system` down to
the decoder, ALU and IF stage. Every bit off gives the unmodified core (checked cycle for cycle below).

- **Zba (1).** `sh1add/sh2add/sh3add` decode and the ALU's existing shift-add operand path, without the
  rest of RV32B (the encodings and datapath Ibex already has for `RV32BBalanced`).
- **Indexed loads (2).** custom-0 `lw.idx` / `lbu.idx` (docs/isa_ext.md A2): a LOAD whose address
  operand B is rs2 instead of the I-immediate; funct3 is the LOAD width code, so the LSU sees an ordinary
  word or unsigned byte load. Other custom-0 encodings stay illegal.
- **Fusion (4).** The IF stage matches the head instruction and the next one, expanded by a second
  compressed decoder, against the two frozen families (`slli X,A,k ; add X,X,B` or `add X,B,X`, k 1..3,
  B != X; `add X,A,B ; lw/lbu X,0(X)`; X != x0 and no x0 source in the add, since that is a move the
  rewriter leaves alone; compressed forms included) and hands ID one instruction in
  the internal encoding of the equivalent new instruction, flagged `instr_fused`. The fetch FIFO gets a
  lookahead port over its stored words plus the word arriving from memory this cycle, and can pop two
  words at once. The pair is atomic: an interrupt or fault is taken at the first PC with nothing
  written. The fused encodings are legal only when flagged, so with fusion alone a binary containing
  `sh2add` or `lw.idx` still traps. Fusion is built for this configuration (no writeback stage, PMP,
  ICache, branch predictor or dummy instructions; Zcmp excluded); others stop at elaboration.
  `mhpmcounter13` counts fused pairs retired; `minstret` counts retirements, so a pair counts once.
- The tracer prints `lw.idx` / `lbu.idx`; a fused pair appears as one line with the synthesised mnemonic.

```sh
ibex/patch.sh                      # worktree third_party/ibex-xrvlat + patch (REGEN=1 rewrites the patch)
XRVLAT=3 ibex/build-sim.sh         # -> build/sim-small-x3/... (XRVLAT=N: --Xrvlat=N, MHPMCounterNum=11)
XRVLAT=4 ibex/run.sh build/sw/coremark.elf
ibex/test/run.sh                   # unit tests against Spike (SEEDS="$(seq 1 40)" for the full run)
ibex/build-embench.sh base         # Embench-IoT for Ibex (variants base, a1a2, zba-gcc, zba-a2, zcmp, zcb-zcmp, zcmp-zba-a2, a1a2a4, zba-a2a4)
IBEX_ZC=ZcaZcbZcmp XRVLAT=3 ibex/build-sim.sh   # Ibex's own Zcb + Zcmp in place of small's Zca (F21)
ibex/run-embench.sh base 4         # -> results/embench/base-x4.tsv
python3 ibex/embench_summary.py    # -> results/embench/summary.tsv
```

Models used: x0 (patched, everything off), x3 (new-instruction route: Zba + indexed loads), x4 (fusion
only), x7 (all). The patched Spike (`spike/build.sh`) is the golden model.

### Unit tests against Spike (`test/`)

`gen_fuse_test.py` writes random programs that run unchanged on Spike and on the simple system
(`tohost` is the simple system's halt register): every variant of both pattern families
(compressed and not, operand orders, X = A / B / fresh), near misses that must not fuse (shift amounts
0, 4-31, `add X,X,X`, another destination or base, load offsets, `lb`/`lh`, x0), branch targets and short
loops at all halfword alignments, stores, explicit `sh{k}add` / `lw.idx` / `lbu.idx` (`ext`), and the
same explicit instructions where they must raise an illegal-instruction trap (`neg`; the handler records
mcause, mtval and mepc in registers). Corner blocks add opcode near misses (`sub`/`or`/`mul`... as
the second, `srli`/`srai`/`addi` as the first), A = B, x0 operands (`mv X,B ; lw X,0(X)` must not
fuse), `slli ; add ; lw` chains and a branch into the second instruction of a pair. Odd seeds take
random timer interrupts on Ibex only (a self-re-arming handler that preserves all registers). `compare_trace.py` walks Ibex's trace against
Spike's commit log: PC, instruction word, every register write and store must match; a fused retirement
must equal the next two Spike commits (same destination, same final value, same next PC); a trapping
instruction must be followed by the vector; a fused pair containing a move fails. `run.sh` runs base
programs on x0/x3/x4/x7, ext on x3/x7 and neg on x0/x4, and passes only if all 8 comparisons per seed
pass.

Result (40 seeds, 2026-11-09): 320/320 pass; 868,880 Spike commits compared, including 20,544 fused
pairs, 17,532 interrupts and 9,712 traps. The first full run found a checker bug (a trap right after a fused pair), and
the first Embench run found that a lookahead over stored FIFO words only never fires on straight-line
code fetched at one word per cycle; the lookahead now includes the word arriving from memory.

### Embench-IoT harness (`sw/embench/`, `build-embench.sh`, `run-embench.sh`)

Embench has no Ibex port, so this is ours: `crt0.S` (sets gp, clears bss, prints any trap and halts),
`boardsupport.c` (`start_trigger` zeroes and enables every counter, `stop_trigger` inhibits and reads
them, so the numbers cover `benchmark()` only; `embench_report` prints `EMBENCH rc=... mcycle=...
minstret=... hpm3..hpm13`), `link.ld` (Ibex's memory map with binutils' default `__global_pointer$`,
so data accesses relax as in the corpus builds). The benchmark sources are compiled with exactly the
corpus flags (`corpus/lib/embench-iot.sh`, `corpus/common.sh`; GLOBAL_SCALE_FACTOR 1, WARMUP_HEAT 1)
through the same compiler or rewriter wrapper as week 5, so the application code is the code measured
on Spike. The harness objects are linked from `libembibex.a` and never rewritten. rc 0 means
`verify_benchmark()` accepted the result.

All 19 programs x {Os, O2} x {base on unmodified Ibex, x0, x3, x4; a1a2, zba-gcc, zba-a2 on x3; base, zcmp,
zcb-zcmp, zcmp-zba-a2 on x3 with Zcb+Zcmp; a1a2a4, zba-a2a4 on x3} verify (494/494). Base binaries run cycle for cycle identically on the unmodified core, x0 and x3 (38/38).
First numbers are in `results/embench/summary.tsv` and docs/findings.md F19-F23; the per-site cycle
analysis is week 7.

## Week 7: per-site cycle accounting, code layouts, the 3-stage core

```sh
PROFILE=1 XRVLAT=0 ibex/run.sh build/embench/base-L0/O2/crc32.elf   # per-PC cycle profile of the timed region (profile.tsv)
LAYOUT=0 ibex/build-embench.sh base        # sites labelled (__rvs_*), instructions kept; LAYOUT=1.. alternative layouts
PROFILE=1 ibex/run-embench.sh base-L0 0    # counters + profiles (build/profile/), totals checked against mcycle/minstret
python3 ibex/site_profile.py base-L0 0 a1a2a4-L0 3     # split one cycle difference by site (rewrite route)
python3 ibex/site_profile.py base-L0 0 base-L0 4       # the same for fusion (one binary, two cores)
ibex/run-sites.sh                          # all of it for seeds 0..4 and the three comparisons
python3 ibex/site_summary.py               # spread over layouts -> results/embench/site_summary.tsv
IBEX_WB=1 XRVLAT=3 ibex/build-sim.sh       # 3-stage model (writeback stage); IBEX_WB=1 on run.sh, run-embench.sh, test/run.sh
```

- `profile_trace.py` reduces the tracer's log, read from a named pipe, to one row per (PC, instruction):
  retirements and cycles, a retirement being charged the cycles since the previous one. Nothing is written
  to disk but the table; its totals must equal the counters or the run fails.
- `rewrite/peephole.py --mark` puts a local label on every site, `--keep` leaves the site unrewritten (the
  reference binary, byte-identical code to the unmarked build), `--layout SEED` pads about half the functions
  with a 2-byte nop. `site_profile.py` pairs the two binaries' instructions function by function and asserts
  that its five terms (site, the instruction after, rest of the function, other functions, unaligned) add up
  to the difference in `mcycle`.
- Results: docs/findings.md F26 (per site and layout band), F28 (3-stage: lockstep tests 160/160, the same
  cycles per site as on the 2-stage core), F29 (GCC's scheduler off, `XTAG=nosched`).
- Do not edit the `ibex/*.sh` scripts while `run-sites.sh` is running: bash reads a script as it executes it.
- macOS: if the host compiler cannot link (an Xcode older than the Command Line Tools SDK), `env.sh` selects
  Xcode's own SDK through `SDKROOT`.

### After the project review (2026-11-23)

- RTL fix: a scaled indexed load that crosses a word boundary now forms its second address with a plain add
  (`ibex_id_stage.sv`, in the patch). `ibex/test/misaligned.sh` checks `lh`/`lhu`/`lw` at every scale and byte
  phase against the three-instruction chain on x3, x7 and x3-wb (108 checks each).
- The lockstep generator also emits x0 destinations and, directly after an indexed load, a second indexed
  load, an ALU or `sh{k}add` use of the value, or a branch on it. Current totals: 2-stage 320/320 (903,176
  commits, 20,507 fused pairs, 18,151 interrupts, 10,556 traps), 3-stage 160/160 (451,588 commits). The totals
  quoted in the week-6 section above are from the run before A4.
- A fused pair that faults reports the first instruction of the pair in `mepc`. It is equivalent to the
  unfused pair for a handler that retries or aborts, not for one that skips the faulting instruction.
- The fusion guard is a simulation-time `$fatal` (a model built with `IBEX_WB=1 XRVLAT=4` aborts when run).
- `--layout` uses an independent hash per seed (blake2b); the first sweep's seeds were correlated.
- `site_profile.py` also reports sites that are branch targets separately (`*_bt` columns): away from branch
  targets a site saves exactly one cycle per instruction removed.
