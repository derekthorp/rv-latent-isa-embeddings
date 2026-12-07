# Week 3 baselines: summary (corrected 2026-10-25, after adversarial review)

All numbers are on the rv32imc-multilib corpus (10 training libraries, Embench-IoT + CoreMark held out).
Regenerate: `baselines/ngram.py`, `baselines/bpe.py --weight {dyn_lib,static_lib,dyn_raw}`,
`baselines/dfg.py`, `baselines/arise.py [--permissive]` (after the normalize stages).

Corrections relative to the first version of this summary are marked **[corrected]**.

## Weighting

Per-library normalisation (`dyn_lib`, each training library = one unit) is primary; raw executions are
secondary. Per-library weighting amplifies small libraries, so `dyn_trim` (lib minus the pattern's largest
library) and the flags `robust` (present in >=7 libraries, top library <=60%) and `robust_dyn` (same, but
counting libraries that EXECUTE the pattern) are used for candidate lists. Weights are attributed to the
library whose programs executed or contain the code (`copy_weights.parquet`), and taken at each window's
first instruction **[corrected: was the block's first instruction; 2% of weight moved]**.

## Abstraction **[corrected]**

Link-layout artefacts (U-type uppers, the low half of lui/auipc addresses, stack and gp offsets) and
commutative operand order fragmented single idioms across hundreds of keys: `auipc;addi` across 165
patterns, `lui;addi` across 205, the stack `lw;lw` pair across 37. They are now single tokens
(`u`, `lo`, `s`, `g`) and commutative sources are canonicalised. Distinct k=2 patterns: 82,746 -> 60,193.
Two consequences: `lw r0,s(sp) ; lw r1,s(sp)` is the top dynamic pattern (dyn_trim 0.0174, ahead of
`mv;mv` at 0.0099), and `auipc r0,u ; addi r0,r0,lo` is the top static pattern by 1.3x (static_trim 0.060).

## n-gram ranking (ngram_k{2,3,4}.tsv)

dyn_trim k=2 leaders, all robust_dyn (executed in all 10 libraries): stack `lw;lw` and `sw;sw` pairs,
`mv;mv`, `addi sp;ret`, paired increments, same-register word fill `sw;sw`, byte copy `lbu;addi`,
`slli 2;add` indexing, `sb;bne` loop tail, prologue `addi sp;sw`, `mv;jal`, `auipc;addi`. Static leaders:
`auipc;addi` address formation, stack pairs, `mv;jal`, `mv;mv`, `addi lo;jal`, `lui;addi`.
Small-library-dominated entries in the top 25: lib=7, trim=2, raw=0 (before the abstraction fix; the
corrected ranking's top 15 has none).

## Byte-pair merging (bpe_*.tsv)

150 merges under dyn_lib: 105 pairs, 29 triples, 16 quads. Four-wide stack load and store runs merge by
rank 6 and 10; other macros: byte-copy loop body `lbu;addi;addi`, indexed load `slli 2;add;lw`, epilogue
`lw;addi sp;ret`, prologue `addi sp;sw;sw ra`, `mv;mv;jal`. The merge criterion counts all adjacent
occurrences (overlaps included, as in standard BPE); `merged_weight` records what was actually merged
**[corrected: documented]**. Top-50 overlap dyn_lib/dyn_raw 24, dyn_lib/static_lib 18; BPE pairs vs n-gram
dyn_trim top-50: 34. Small-library artefacts are explicit in the concentration column (Zephyr volatile
counter `lw;addi;sw` 62% Zephyr; picolibc `sb;addi;addi;bne` in 2 libraries).

## Dataflow-graph mining (dfg_pairs.tsv) **[corrected]**

The first version treated a chain that overwrites its own register (`slli a0,a0,2 ; add a0,a0,a1`) as
not fusable; the intermediate is dead by construction. Fixed in windows.py, dfg.py and arise.py.
Of 556,830 dependent pairs inside training blocks, 234,690 are adjacent. Non-adjacent pairs with a
private, dead intermediate carry 12.1% of the per-library weight that adjacent pairs carry (was reported
as 3.5%), and 78% of that weight could be made adjacent by a legal reorder. Leaders: `add;add`
accumulate (64% of its weight is non-adjacent), `slli 2;add`, `lui;addi`, `mul;add`, `xor` chains,
byte assembly `lbu;slli 8/16/24` and `slli;or`, `slli 16;srli 16` sign/zero extension. The scheduler
separates a meaningful minority of fusable pairs; n-gram rankings should be corrected by `dyn_lib_total`.

## ARISE-style generator (arise_results_{strict,permissive}.tsv) **[corrected]**

Reimplemented from arXiv:2508.07725 with stated assumptions A1-A8 (arise.py). Evaluation follows the
paper's Algorithm 1: the selected 16 shapes are rescanned over each build with greedy non-overlapping
matching and narrower immediates allowed **[corrected: the first version credited only slices the
generator had produced, under-counting held-out matches]**. Like-for-like comparison is suite-wide
selection (one 16-set) in-sample vs train-selected applied held-out **[corrected: the first version
compared held-out against per-program in-sample selection]**. Means are over the 42 held-out builds
(19 Embench-IoT + 2 CoreMark programs x -Os/-O2); ARISE averaged over 22 Embench programs.

| metric | ARISE paper (in-sample) | in-sample suite-wide: strict / permissive | train-selected -> held-out: strict / permissive |
|---|---|---|---|
| static size | 1.48 | 1.10 / 1.62 | 0.51 / 0.86 |
| dynamic size | 3.84 | 3.01 / 4.31 | 0.67 / 0.50 |
| dynamic count | 7.39 | 4.21 / 5.36 | 2.13 / 1.81 |

Static on held-out code whose function body does not occur in training (app-only): strict 0.97 in-sample
/ 0.48 held-out; permissive 0.77 / 0.59.

Conclusions. (1) With the liveness fix, the strict variant (intermediates dead, as the paper states) is
already in the paper's range; the earlier inference that ARISE must fuse live intermediates is withdrawn.
(2) Selected on the training corpus and applied to held-out programs, gains fall 2x (static, dynamic count)
to 4.5x (dynamic size) **[corrected: not "an order of magnitude"]**; the 16-sets selected in-sample and on
training share 1-7 patterns. (3) ARISE's ALU-only scope excludes the largest idioms (stack runs, moves,
address formation). Compiler differs (GCC -Os/-O2 rv32imc here; LLVM/Seal5 -Oz IMACFD in the paper), so
absolute numbers are not expected to match.

## Held-out leakage **[added]**

70.6% of held-out static bytes (mean over builds) are function bodies byte-identical to training ones
(newlib, libgcc); they carry 2.66% of held-out executions on average (max 16.7%, tarfind). Held-out
static improvements are therefore mostly in-sample unless restricted to unshared code (reported above).

## Known small issues (from review, not yet changed)

- `robust` counts static presence; use `robust_dyn` for dynamic rankings.
- The ABI return rule marks t0-t6/a2-a7 dead at `ret`; FreeRTOS's `xPortStartFirstTask` restores them
  for the task and is misclassified (negligible weight).
- `addi r0,r0,1 ; jal x0` is 96% -Os (un-rotated loops); all other top-25 patterns are 32-66% -Os.
- Static per-library sums are off by <=3e-5 (compressed/uncompressed copies of one body differ in bytes).
