# Week 5: rewriter, golden model, measured vs predicted (2026-11-02)

All numbers on the held-out suite (Embench-IoT 19 programs x {Os, O2}, CoreMark 2 x {Os, O2}: 42 builds),
rebuilt on Linux with the project toolchain (gcc g6afcc4f6d 16.1.0, riscv-gnu-toolchain 33eb59a, same
multilib) and run on Spike 5ef2766 under pk32 9c61d29. Regenerate: `rewrite/build.sh <variant>` for
baseline, null, a1, a2, a1a2, zba-gcc; `rewrite/compare.py <variant>`; `rewrite/predict.py`.

## Bring-up checks

| check | result |
|---|---|
| Linux baseline vs committed corpus (`corpus/builds`, `corpus/counts`) | user instructions 42/42 equal, pc count tables 42/42 byte-identical, .text bytes 42/42 equal; ELF hashes differ (DWARF paths) |
| Linux baseline vs the Mac ELFs of the release bundle | executable sections byte-identical for 38/42; CoreMark's four differ only in offsets into `.rodata`, which is 48 bytes smaller on Linux because newlib's assert strings embed the (shorter) toolchain source path |
| `null` variant (compiler wrapper, -S then -c, no patterns) vs baseline | ELF byte-identical 42/42 |
| Spike `xrvlat` patch unit test (`spike/test/run.sh`) | 807 checks pass on `toolchain/spike-ext`; `lw.idx` is an illegal instruction without `_xrvlat` and on the unpatched Spike |

## Verification of the rewritten binaries

Every variant, all 42 builds: Spike exit 0 and captured output identical to the baseline. What that means per
suite: Embench programs print nothing, and `main` returns 0 only if the program's own `verify_benchmark()`
accepts the computed result (`support/main.c`), so for the 38 Embench builds the check is the self-check
plus the absence of any pk or Spike error text; for CoreMark the four captures are byte-identical, including
the three CRC lines that `core_main` checks against built-in references. (CoreMark's `Total ticks` line is
the same constant 2147480 in every run, since `clock()` saturates under pk, so the mask `compare.py` applies to
the timing lines changes nothing here.) No misaligned `lw.idx` occurred; it would have aborted under pk,
which cannot emulate custom-0.

## Measured savings (mean over 42 builds; suite-wide in brackets)

| variant | sites | dynamic instructions | ELF .text bytes | app-only bytes (linked) |
|---|---|---|---|---|
| a1: `slli k ; add` -> Zba `sh{k}add` | 994 | 1.129% (1.095%) | 0.039% | 0.162% (0.163%) |
| a2: `add ; l{w,bu} 0(x)` -> `lw.idx` / `lbu.idx` | 128 | 0.993% (1.152%) | 0.051% | 0.179% (0.144%) |
| a1a2: both | 1,096 (994 + 102) | **1.676% (1.811%)** | 0.088% | **0.324% (0.298%)** |
| zba-gcc: GCC `-march=rv32imc_zba`, no rewriter | 1,513 `sh{k}add` | 2.072% (2.350%), range -6.5% to +17.3% | 0.132% | n/a |

App-only bytes are the linked sizes of the program's own functions (FUNC symbols whose names come from the
program's objects), the same footing as the funnel's app-only column (F15). The wrapper's own `.apptext`
(object `.text` before linker relaxation) is up to 40% larger and is only a cross-check.

a1 and a2 do not add: a `slli ; add ; lw` chain gives the add to a1 (greedy, left to right), so a2 loses 26
of its 128 sites when both run. The compiler route is a different experiment: with Zba known, GCC changes
code generation beyond the two-instruction sites (more `sh{k}add` from strength reduction, different
scheduling), so some programs get faster (nettle-aes -Os 17.3%) and some slower (tarfind -O2 -6.5%,
picojpeg -O2 -2.2%); it is reported for deliverable 5, not as a measurement of the two candidates.

Sites by abstracted form (a1a2):

| form | sites | builds |
|---|---|---|
| `slli r0,r0,2 ; add r0,r0,r1` | 819 | 20 |
| `slli r1,r0,2 ; add r1,r1,r2` | 65 | 17 |
| `slli r1,r0,3 ; add r1,r1,r2` | 29 | 10 |
| `add r1,r0,r1 ; lbu r1,0(r1)` | 29 | 8 |
| `add r0,r0,r1 ; lbu r0,0(r0)` | 29 | 6 |
| `slli r1,r0,1 ; add r1,r1,r2` | 27 | 9 |
| `add r2,r0,r1 ; lbu r2,0(r2)` | 23 | 7 |
| `slli r0,r0,3 ; add r0,r0,r1` | 22 | 6 |
| `slli r0,r0,1 ; add r0,r0,r1` | 18 | 6 |
| `add r0,r0,r1 ; lw r0,0(r0)` | 9 | 4 |
| `slli r1,r0,2 ; add r1,r0,r1` | 9 | 4 |
| `add r1,r0,r1 ; lw r1,0(r1)` | 6 | 3 |
| `add r2,r0,r1 ; lw r2,0(r2)` (not among the eleven scored keys) | 5 | 5 |
| `slli r1,r0,1 ; add r1,r0,r1` | 5 | 3 |
| `add r1,sp,r0 ; lw r1,0(r1)` | 1 | 1 |
| blocked by a branch-target label between the pair | 1 | 1 |

379 of the 994 a1 sites are in nsichneu (in each of -Os and -O2), executed 3 times per build: static sites
and dynamic weight are unrelated there.

## Measured vs predicted

`rewrite/predict.py` matches the same patterns on the baseline binaries' basic blocks (as the funnel does)
at three levels; the week-4 funnel numbers are from `learned/out/funnel.tsv` and `week4_summary.md`.

| prediction | dynamic instructions, mean (suite-wide) | app-only bytes |
|---|---|---|
| week-4 funnel, eleven single-cycle keys as a set (F15) | 2.26% | 0.6% |
| week-4 funnel, the six A1/A2 keys scored one at a time: 0.60 + 0.62 + 0.57 + 0.25 + 0.22 + 0.01 | 2.27% before overlap | |
| key level on the baseline binaries: any shift amount, any load offset, all code | 1.810% (1.913%) | |
| pattern level: k in {1,2,3}, offset 0, all code | 1.682% (1.814%) | |
| app level: pattern level, program's own functions only (what the rewriter can reach) | 1.676% (1.811%) | 0.322% |
| **measured, a1a2** | **1.676% (1.811%)** | **0.324% (0.298%)** |

Measured equals the app-level prediction on every one of the 42 builds (1,096 sites both ways; the
instruction totals agree on 41 builds and differ by 2 instructions on huffbench -Os), and the bytes saved
agree on 41 builds (498 vs 496 in total), so the rewriter realises exactly what the block-level matcher
says it should. The drop from the key level has two measured parts: keys abstract the immediate, and shift
amounts outside 1..3 plus non-zero load offsets carry 0.13 points (mostly huffbench's `slli 4`/`slli 5`
indexing and `add ; lw 4(x)` field loads); and 330 of the 1,426 pattern-level sites are in newlib, out of
the rewriter's reach, worth 0.006 points (240 of them in CoreMark's printf path, executed 65 times in all).
The per-key funnel figures scored alone overlap on `slli ; add ; lw` chains, which is why their sum
(2.27%) is above the key level matched jointly (1.81%).

## Where the saving is

Measured per build, the largest: huffbench -Os 6.6%, xgboost -Os 5.6% and -O2 5.2%, md5sum -Os 5.2% and
-O2 2.5%, nettle-aes -Os 4.6%, crc32 4.3% / 4.5%, aha-mont64 3.5% / 3.0%, qrduino 3.1% / 3.4%,
sglib-combined 2.4% / 2.6%, picojpeg 1.6% / 2.0%; CoreMark 1.56% at -Os and 0.59% at -O2. Seven builds have
no site at all (depthconv -O2, matmult-int -Os, nettle-sha256 -Os, statemate and tarfind at both levels), and
slre -O2 has 12 sites that never execute. The dynamic saving is a few hot loops: in xgboost one `add ; lbu`
in `predict` executes 366,564 times and is the whole 5.6%.

## What this says for weeks 6-7

The new-instruction route costs nothing in correctness (self-checks and CRCs pass, no trap difference
exercised) and realises 1.7% of dynamic instructions on this suite for two decoder additions; A1 needs no
new encoding at all. The fusion route has the same 1,096 sites to find, plus the one pair split by a label
and the 0.13 points of wider immediates it could not fuse either. The week-6 Ibex work should therefore be
judged on cycles per site (a fused pair saves an issue slot only if the second instruction would have
stalled or occupied a cycle), and the week-7 cost model on area per 1.7% rather than on instruction count.
