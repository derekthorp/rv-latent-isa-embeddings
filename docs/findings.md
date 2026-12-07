# Findings log

One entry per established result. Each gives the claim, the evidence, the
caveats, and how to reproduce it. Dates are when the result was established; the git log around that date
has the commits. Entries are updated in place when a later check changes them, with the change noted.

## F1. The stock toolchain's libc carried no compressed instructions (2026-10-25, week 1 correction)

**Claim.** Homebrew's riscv-gnu-toolchain ships only an rv32im/ilp32 multilib, so every program's newlib,
libm and libgcc code was built without the C extension: 0% 16-bit instructions in libc.a, against 50-56%
once rebuilt for rv32imc. With that libc the corpus-wide compressed share was 37-40% and the application
code's 57-60%; after the rebuild libc is 54% and libgcc 50%.
**Why it matters.** Static byte weights, the compressed-share comparison with Waterman, and the RVC baseline
the funnel measures against were all wrong for 70-99% of the bytes in small programs.
**Fix.** riscv-gnu-toolchain built from source with `--with-multilib-generator="rv32imc-ilp32--;rv32im-ilp32--"`
(`scripts/setup-toolchain.sh`, ~30 min); corpus rebuilt (`scripts/rebuild-corpus.sh`). Found by the week-2
adversarial review.
**Reproduce.** `riscv64-unknown-elf-gcc -march=rv32imc -mabi=ilp32 -print-multi-directory` on each toolchain;
`normalize/report.py` -> `compressed_share.tsv`.

## F2. Per-address count tables replace full traces at ~1/1000 the size with no loss for within-block weights (2026-10-21)

**Claim.** Every instruction in a basic block executes as often as the block, so a per-address execution
count plus a taken-edge count carries the exact dynamic weight of any within-block window. 70 TACLeBench
builds: summed counts matched the full-trace instruction totals exactly; 1.4 GB of traces -> 1.6 MB.
**Caveat.** Block order and data values are dropped; runs are deterministic, so a full trace can be
regenerated (`FULL_TRACE=1`).
**Reproduce.** `corpus/counts.awk`; `corpus/common.sh` (build_one).

## F3. Spike does not log a trapping instruction; this hides ecalls and misaligned accesses (2026-10-25)

**Correction (2026-11-23, project review).** The counts are from an earlier build of the tables; the current data give 1,559 non-uniform blocks of 660,697 and 34,625 commits restored. The conclusion is unchanged.

**Claim.** In Spike's commit log an instruction that traps is not committed. Under the proxy kernel that is
every `ecall` and every misaligned load/store (pk emulates it in software and skips the instruction); in
bare-metal images, the instruction interrupted by a timer tick. Each also leaves a spurious edge in the
edge table. 1,540 of 661,232 executed blocks (0.23%) had non-uniform raw counts, 1,480 of them ending in
ecall; the correction restores 34,520 of 4.33 billion commits.
**Fix.** Block weight = max raw count in the block; edges from non-control-transfer instructions and from
`mret` are not leaders. Confirmed independently by the week-2 review.
**Reproduce.** `normalize/blocks.py`; `normalize/out/blocks_report.tsv`.

## F4. Library code dominates small binaries; dedup by normalised fingerprint collapses it 10x (2026-10-25)

**Correction (2026-11-23, project review).** `fac` is 5,922 bytes at -Os in the current corpus, not 8,340. The dedup totals (131,972 to 12,791 functions; 12.9M to 1.45M instructions) reproduce.

**Claim.** TACLeBench's `fac` is 124 bytes of benchmark inside 8,340 bytes of newlib (99%). Fingerprinting
functions on their instruction sequence with link-time material removed (branch/jump offsets, U-type
uppers, gp-relative and lui/auipc-low immediates) collapses 131,972 training function instances to
12,791 distinct bodies and 12.9M training instructions to 1.45M. Raw-byte hashes do not work: the same
newlib function hashes differently in each program because of relocated call targets.
**Caveat.** Dedup is by name-independent body; newlib, picolibc and Zephyr's memset remain three bodies, as
intended. Os and O2 builds link identical library code; a body shared across opts counts once statically.
**Reproduce.** `normalize/dedup.py`; `normalize/out/functions.parquet`.

## F5. A static instruction carries ~14.4 bits against the 22.7 the RVC mix spends on it (2026-10-25)

**Claim.** On deduplicated training code the unigram entropy of the whole instruction (mnemonic + fields)
is 14.4 bits static, 12.1 bits dynamic; the encoding spends 32 bits after expansion and 22.7 bits on average
as actually encoded with RVC. Per field: R-type opcode 1.4 of 7 bits, rd 3.8 of 5, rs1 2.7 of 5, jal offset
14.1 of 21. The static mnemonic ranking (addi 18%, lw 18%, add 14%, sw 12%, jal 9%) matches the shape of
Waterman's RV32 tables; application-code compressed share 57-60% is in his range.
**Caveat.** Unigram, no context; the week-4 model's bits-per-instruction is the context-aware version.
**Reproduce.** `normalize/report.py` -> `field_entropy.tsv`, `mnemonics_static.tsv`, `entropy.png`.

## F6. The dynamic weighting scheme changes which patterns rank first (2026-10-25)

**Correction (2026-11-23, project review).** Four figures are stale against the current tables: the four largest programs carry 29.8% of raw executions (not 34%), SQLite's bulk insert 3.4% (11% was its share as the canonical host of shared code), TACLeBench is 34.1% of builds (114 of 334, not 52%), and the trim/raw top-25 overlap is 16, not 14. The reason for per-library weighting stands.

**Claim.** Raw executions are concentrated (four programs = 34% of training executions before dedup;
SQLite bulk insert alone 11% after). Per-program normalisation swaps that for a program-count bias
(TACLeBench, 114 builds, would get 52%). Per-library normalisation (each library one unit) is the primary
scheme; it amplifies small libraries (picolibc/Zephyr/FreeRTOS test loops: 7 of the top 25 before the
trim), so the trimmed variant (minus the pattern's largest library) and a robustness flag (>=7 libraries,
none above 60%) are used for candidate lists. Top-25 overlap between schemes: trim/lib 20, trim/raw 14.
**Reproduce.** `baselines/ngram.py` -> `ngram_summary.txt`; `normalize/out/copy_weights.parquet`.

## F7. Robust two- to four-instruction idioms on this corpus (2026-10-25, corrected same day)

**Correction (2026-11-23, project review).** "Robust in all ten libraries" overstates five of the top eleven patterns: newlib code linked into every program is counted once per library, and word fill `sw;sw`, `addi;sb`, `sb;bne`, `lbu;addi` and the paired increments are 85 to 100% libc (ranks 1,492, 223, 147, 132 and 30 when only application code is counted; 5 to 9 application libraries execute them). The top-25 overlap between all code and application-only code is 19. `sb;bne` executes in nine libraries, not ten. Not regenerated: read these five as libc idioms.

**Claim.** Executed in all 10 training libraries and present in the held-out programs: stack load/store
pairs and four-wide runs, register-move pairs before calls, paired pointer increments, same-register word
fill, byte copy (`lbu;addi`), shift-by-two-then-add indexing (and `slli;add;lw`), store-then-branch loop
tails, `addi sp;ret` epilogues, `auipc;addi` and `lui;addi` address formation. Static leader: `auipc;addi`
(1.3x the next). Dynamic leader: the stack `lw;lw` pair.
**Correction.** The first ranking fragmented these across immediate-width and operand-order variants
(82,746 -> 60,193 distinct two-instruction patterns after fixing the abstraction), which hid both leaders.
**Reproduce.** `baselines/ngram.py`, `baselines/bpe.py`; `baselines/out/week3_summary.md`.

## F8. The scheduler separates a meaningful minority of fusable pairs: 12% (2026-10-25, corrected same day)

**Correction (2026-11-23, project review).** The 12% divides the non-adjacent fusable weight by all adjacent two-instruction windows, dependent or not. Against adjacent pairs that pass the same private-and-dead test (weight 0.1120 adjacent, 0.1094 non-adjacent; `baselines/dfg.py` now prints both and writes `baselines/out/dfg_summary.txt`), **49% of the fusable pair weight is non-adjacent**. The scheduler separates about half of what could be fused, not a meaningful minority, which is what F29 then measures directly.

**Claim.** Non-adjacent dependent pairs whose intermediate is private and dead carry 12.1% of the
per-library weight that adjacent pairs carry; 78% of that could be made adjacent by a legal reorder.
Concentrated in accumulate chains (`add;add`, 64% non-adjacent), `slli 2;add`, `lui;addi`, `mul;add`,
xor chains, and byte-assembly (`lbu;slli`, `slli;or`). N-gram rankings should be corrected by adding
non-adjacent weight.
**Correction.** First reported as 3.5%: the liveness test treated a chain that overwrites its own
register as live. Found by the week-3 review.
**Reproduce.** `baselines/dfg.py` -> `dfg_pairs.tsv`.

## F9. ARISE reproduces in-sample; its gains fall 2-4.5x when selected on training and applied held-out (2026-10-25, corrected same day)

**Correction (2026-11-23, project review).** Two unstated choices move the held-out numbers. Shapes are keyed on register aliasing, so one idiom can take two of the 16 slots, and training selection uses raw counts. With alias variants folded the strict generator gives 1.23 / 3.17 / 4.61 in-sample and 0.48 / 0.93 / 2.69 train-selected on held-out; selection by per-library share gives 0.91 / 2.35 for the dynamic metrics. So the fall is about 1.7 to 3.4 times for the strict variant rather than 2 to 4.5; the permissive variant's dynamic size falls 8.6 times. Two shapes exceed the 32-bit budget after width folding (negligible effect). The committed numbers reproduce as stated; the direction of the conclusion holds.

**Claim.** An ARISE-style greedy generator (arXiv:2508.07725; assumptions A1-A8 in `baselines/arise.py`)
with strict dead-intermediate liveness gives, suite-wide in-sample on the held-out suite, 1.10% static /
3.01% dynamic-size / 4.21% dynamic-count improvement (paper: 1.48 / 3.84 / 7.39, per-program means);
selected on the training corpus and applied to the held-out programs: 0.51 / 0.67 / 2.13. The permissive
variant (no liveness) is 1.62 / 4.31 / 5.36 in-sample and 0.86 / 0.50 / 1.81 held-out. The in-sample and
training 16-sets share 1-7 patterns. ARISE's ALU-only scope excludes the largest static idioms.
**Correction.** First version concluded ARISE must fuse live intermediates and that held-out gains collapse
by an order of magnitude; both came from (a) the liveness bug in F8 and (b) an evaluation that credited only
generator-produced slices and compared against per-program in-sample selection. Withdrawn.
**Caveats.** GCC -Os/-O2 rv32imc vs the paper's LLVM/Seal5 -Oz IMACFD; 42 held-out builds vs 22 programs
(this Embench tree has 19); the paper does not say whether it selected per program or suite-wide.
**Reproduce.** `baselines/arise.py` and `--permissive` -> `arise_results_*.tsv`.

## F10. Held-out programs share 70% of their static bytes with training through libc (2026-10-25)

**Correction (2026-11-23, project review).** Leakage is not only through libc. Two held-out programs exist in the training corpus under other names, by source: Embench `nsichneu` is TACLeBench `petrinet` (55 to 77% of its unshared four-instruction windows occur there) and Embench `statemate` is TACLeBench `statemate` (its hot function carries 87% of executions; some bodies are fingerprint-identical). Four of the 42 held-out builds are affected, nsichneu alone being 16.6% of unshared held-out static instructions, so every application-only static figure (F13, F15, F18) leans on it. F9 without the two programs is 0.55 / 0.74 / 2.35. Measured effect on the scores: with the four builds left out of the scoring (`learned/funnel.py --without nsichneu,statemate`, 38 builds) every funnel figure goes up, not down (found 15.93 / 13.97 app-only / 11.76 / 21.88; implementable 0.40 / 0.81 / 1.53 / 3.00; two-result 0.80 / 1.39 / 1.84 / 4.65), because the two programs contain almost no sites; the same holds on Ibex (F26: 2.58% against 2.31% for the best route). So the overlap does not inflate the held-out results. Done on 2026-11-24: the two TACLeBench programs are excluded from training and every stage was rerun (F31); nothing of substance moved.

**Claim.** Function bodies byte-identical to training ones make up 70.6% of held-out static bytes (mean over
42 builds) and 2.66% of held-out executions (max 16.7%, tarfind). Held-out static metrics are therefore
mostly in-sample; dynamic metrics are not. Static results are also reported on unshared (app-only) code.
**Reproduce.** `normalize/out/functions.parquet` (fp sets); `baselines/arise.py` app-only columns.

## F11. Adversarial review as a method: errors caught per stage (2026-10-25)

Week 2 review: libc without RVC (F1), unbuffered Spike logging (12x slower), stderr leaking into count
tables, CSR immediate in the wrong column, symbol attribution of assembly labels, three unrelaxed Zephyr
builds, two `mv` spellings. Week 3 review: in-place liveness (F8, F9), ARISE evaluation protocol (F9),
abstraction fragmentation (F7), window weights at the wrong position, held-out leakage (F10), commutative
operand order, BPE criterion vs merged weight. Each review found at least one error that changed a
conclusion.

## F12. A canonical dataflow-graph key unites surface variants and surfaces multi-register load/store groups (2026-10-26)

**Correction (2026-11-23, project review).** Key and member counts include patterns that occur only in held-out code (1,902 of the 62,095 two-instruction patterns); on training alone a key has 5.50 members, not 5.7. A key's immediate width was the maximum over held-out patterns too, so the funnel's width test never bound; `baselines/canon.py` now takes widths from training patterns only (F15's corrected numbers include this).

**Claim.** Keying each window by its dataflow graph, normalised for register names, independent-instruction
order, commutative operand order and immediate values, maps 62,095 two-instruction patterns onto 10,951
keys (5.7 per key; 5,133 keys have several members). Most per-pattern leaders survive as single-member keys
(stack pairs, moves, prologue/epilogue). Canonicalisation lifts into the top 25 several computations no single
surface form reached: two loads from one base register (124 variants; best member ranked 41, key ranks 6),
two stores to one base (106 variants; 71 -> 14), two constant materialisations (618 variants; 60 -> 22),
and increment-plus-load (274 variants; 120 -> 24). At three and four instructions the same holds for load and
store triples and quads from one base (288 and 198 variants; best members 71 and 55, keys 8 and 8). The
shift-then-add family (25 variants, shift amounts 1-3, either operand order) gains little because its
dominant form already ranked 8th.
**Why it matters.** These are load-pair/store-pair style instructions (ARM's LDP/STP), which no per-pattern
method ranks because the offsets differ in every instance. A key groups computations, not implementable
instructions: independent-operation keys (increment-plus-load, two constants) need two outputs and are
judged by the hardware filter separately.
**Reproduce.** `baselines/canon.py` -> `canon_k{2,3,4}.tsv`, `canon_summary.txt`; keys per pattern in
`canon_keys.parquet` (joinable to windows.parquet on pattern_id).

## F13. Headroom: an instruction carries about 13 bits given its context; the encoding spends 22.7 (2026-10-28)

**Correction (2026-11-23, project review).** The table gives 42.2% (static) and 43.5% (dynamic) of fetched bits as redundant, not 40% and 45%. And the context-free dictionary recovers 63% of the static gap (22.74 to 16.67 of 9.60 bits) and 40% of the dynamic one, not "a quarter" and "little": most of the headroom is reachable without context.

**Claim.** A small autoregressive transformer over field tokens (mnemonic, registers, immediate class),
trained on canonical training code, needs 9.9 bits per held-out instruction to name the instruction shape
with function-level context, plus 3.2 bits for immediate values within their class: 13.1 bits in total
(13.9 weighted by execution). The RVC mix spends 22.7 bits per held-out instruction statically and
24.6 dynamically. Held-out baselines on the same tokens: a whole-instruction dictionary with no
context (joint unigram) needs 16.7 / 20.2 bits; a field bigram 18.6 / 19.5; block-only context 13.7 / 14.6.

| bits per held-out instruction | static | dynamic |
|---|---|---|
| as encoded (RVC mix) | 22.7 | 24.6 |
| dictionary of whole instructions, no context | 16.7 | 20.2 |
| transformer, context within block | 13.7 | 14.6 |
| transformer, context within function | 13.1 | 13.9 |

**Why it matters.** This is the top of the funnel. Roughly 40% of fetched bits are redundant given context
(static), 45% dynamically. A dictionary of instructions alone recovers a quarter of the static gap and
little of the dynamic one; context recovers the rest. Every compression result (byte-pair macros, the
dictionary track, custom instructions, the week-8 code-length study) is reported against this bound.
**Caveats.** Register tokens are real ABI registers, so this bounds an encoding of the actual binaries;
the payload cost uses an add-one model over each immediate class and is conservative; libc shared with
training is 57% of held-out instructions (F10), and the app-only number (12.9 static) is within 0.2 bits.
Validation loss was still falling slowly at six epochs, so the true bound is a little lower.
**Reproduce.** `learned/headroom.py --context function|block --epochs 6`, `learned/headroom_baselines.py`
-> `learned/out/headroom_*.tsv`.

## F14. The contrastive encoder is reliable at the family level, not at the exact level (2026-10-28)

**Correction (2026-11-23, project review).** The agreement scores were reported on favourable subsets. Exact agreement (0.72) is over the 8,055 held-out forms whose key exists in training and family agreement (0.84) over 11,741; over all 18,321 forms they are **0.32 and 0.54**. On the 3,686 forms whose family is in training but whose key is not, the only place the encoder could contribute something new, family agreement is 0.71, below the 0.80 gate. The family-level pass is carried by exact matches (0.905 on the key-seen subset); 4,542 of 5,999 clusters mix families. Read the verdict as: the encoder reproduces what the discrete keys already give and fails the gate where it would matter. The three encoder runs were also compared on this held-out gate. (Recomputed by inference with the saved v3 weights; v1 cannot be rechecked.)

**Claim.** Three training runs of a supervised-contrastive encoder over window patterns (positives = same
canonical key, weak positives = same opcode family) score 0.78, 0.67 and 0.72 nearest-neighbour exact-key
agreement on 18,321 held-out surface forms never seen in training (gate: 0.80), and 0.82, 0.81, 0.84 at the
family level, against a character n-gram baseline of 0.25. Two-instruction patterns are hardest (0.52-0.60).
**Reading.** The exact level is already solved by the canonical key (F12), so the encoder's only job is
level-4 similarity, where it passes. Its clusters (732 spanning several keys within one family) propose
instructions with an opcode or width field: shift-add with any ALU second step, load-then-increment across
widths, accumulate chains across ops, mixed-width load pairs. They add 1.3 points static and 3.2 points
dynamic to the found weight. A stronger objective (more views, lower temperature, wider model) made the
exact score worse, not better.
**Reproduce.** `learned/encoder.py` (reports `encoder_report*.txt`), `learned/cluster.py --cover 0.9`.

## F15. The funnel: 21% found, 2.3% implementable; "one result" is what the hardware throws away (2026-10-28)

**Correction (2026-11-23, project review).** The hardware filter had three errors, fixed in `learned/hw_filter.py` and rerun with `learned/funnel.py`: its one-result test also demanded that the last instruction produce the result, so `addi ; store` and `op ; branch` forms were filed as two-result; it charged no immediate bits for a branch or jump target; and it counted a shift by 1 to 3 feeding an add as two operations deep, rejecting `slli ; add ; load`. Corrected (held-out, % static / app-only static / dynamic bytes / dynamic instructions): implementable in one cycle **14 keys, 0.48 / 0.88 / 1.39 / 2.72** (was 11 keys, 0.28 / 0.60 / 1.12 / 2.26); genuinely two-result **15 keys, 0.76 / 1.29 / 1.67 / 4.23** (was 40 keys, 2.28 / 2.57 / 2.14 / 5.70); found 15.79 / 13.67 / 11.83 / 21.12. The new implementable candidates are the store with post-increment `addi r0,r0,1 ; sb r1,-1(r0)` (second by training weight after shift-add, F25), the scaled-load chain, and `addi ; sw` of the incremented value. The funnel's shape is unchanged: about a tenth of what is found fits one instruction.

**Claim.** On the held-out suite, every candidate from every ranking would save 15.8% of static bytes and
21.2% of dynamic instructions (17.1% / 24.4% with the encoder's groupings) if hardware imposed no limits.
The Ibex one-instruction constraints leave 11 single-cycle candidates saving 0.3% static / 2.3% dynamic;
the best single one saves 0.6% dynamic. Patterns rejected only for producing two results (paired moves,
paired increments, byte-copy bodies) would save 2.3% static / 5.7% dynamic with a second register write
port or a two-cycle sequence, the design point Zcmp chose.
**Why it matters.** This is the plan's "found minus realised" number, measured before any RTL: the
constraint that costs most is not datapath depth or immediates but the single destination. The plan's
week-4 gate (>= 2% from an implementable candidate) is met only by the eleven as a set, not individually,
and not at all for static size; the static headroom (F13) is reachable only by encoding, not fusion.
**Reproduce.** `learned/hw_filter.py`, `learned/funnel.py --per-key` -> `learned/out/funnel.tsv`,
`candidates.tsv`; summary in `learned/out/week4_summary.md`.

## F16. Optimal code lengths: a corpus-optimal 16-bit set gains 8-9% over RVC; unlimited-length codes gain 25% static but 8% dynamic (2026-11-02)

**Correction (2026-11-23, project review).** "The headroom is almost entirely context" is contradicted by the table's own unlimited-length row (16.9 bits): context accounts for about 3.5 of the 9.6 bits, and what limits single-instruction codes is the two-length-class restriction. The three-class split was chosen on held-out scores; the training-best split gives 21.22 bits dynamic, not 21.11 (static unchanged).

**Claim.** With the headroom model's instruction shapes (mnemonic, real ABI registers, immediate class) as
symbols and a payload field for the immediate's value (scaled by access size for loads and stores, as RVC
does), a two-length-class code whose 16-bit forms are chosen by corpus frequency, trained on canonical
training code and scored on the held-out suite, spends 20.8 bits per instruction statically and 22.6
dynamically against RVC's 22.7 / 24.6: 8.7% / 8.0% fewer bits, with 70% / 59% of instructions in 16 bits
against RVC's 58% / 47%. A third class (16/24/32) reaches 18.9 / 21.1. An unrestricted Huffman code over
shape-plus-width symbols with a flat payload reaches 16.9 static (25.5% fewer) but only 22.5 dynamic
(8.5% fewer): its in-sample dynamic floor is 12.4 bits, so a dynamically tuned code fits the training
programs' hot loops and does not transfer. One class (32 bits everywhere) costs 32.

| bits per held-out instruction | static | dynamic | share in shortest class (static / dynamic) |
|---|---|---|---|
| RVC as encoded | 22.7 | 24.6 | 58% / 47% |
| one class (32) | 32.0 | 32.0 | |
| two classes 16/32, corpus-optimal 16-bit dictionary | 20.8 | 22.6 | 70% / 59% |
| three classes 16/24/32 | 18.9 | 21.1 | 70% / 57% |
| unlimited (Huffman over shape and width, flat payload) | 16.9 | 22.5 | |
| context model, for reference (F13) | 13.1 | 13.9 | |

**Why it matters.** RVC's hand-chosen 16-bit set is within 9% of the best two-class code this corpus
allows; knowing the frequencies exactly buys about 2 bits per instruction. The 42% static headroom (F13) is
therefore almost entirely context between instructions, not the frequencies of single ones, and dynamic
headroom is reachable only by context too: an ideal prefix code tuned on training hot loops barely
transfers. This bounds Track B (a dictionary of single instructions is worth about 2 bits; sequences and
context hold the remaining 6-9) and settles the plan's week-8 stretch item early.
**Caveats.** The 16-bit class is a dictionary of whole shapes with real registers (CodePack-style), not
structured formats like RVC's, so it covers no shape unseen in training (2.7% of held-out instructions)
while RVC's formats do; the greedy multiple-choice knapsack is near-optimal, not optimal; the payload is a
flat field (the entropy-coded, add-one-smoothed joint unigram of F13 gives 16.7 / 20.2, so the dynamic
figure is sensitive to smoothing); `c.addi16sp`-style scaling of `addi sp` is not modelled, which slightly
favours RVC; the three-class split is a four-point sweep; decode cost of a 17,831-entry dictionary is
ignored.
**Reproduce.** `learned/code_lengths.py` -> `learned/out/code_lengths.tsv` (about 20 s).

## F17. The rewriter realises the predicted saving exactly: 1.7% of held-out dynamic instructions for shift-add and indexed load, every rewritten build passes its self-check (2026-11-02)

**Correction (2026-11-23, project review).** "Equal to the prediction" needs its qualifier: the matching prediction (`rewrite/predict.py`) uses the rewriter's own matching rules and was computed alongside it. The week-4 funnel's figure for its implementable set was 2.26% for eleven keys, of which the two built families were the part realised here.

**Claim.** An assembly-level rewriter (`rewrite/peephole.py`) turns the frozen A1 pattern (`slli rd,rs1,k ;
add rd,rd,rs2`, k in 1..3) into Zba `sh{k}add` and the A2 pattern (`add rd,rs1,rs2 ; l{w,bu} rd,0(rd)`) into
the custom-0 `lw.idx` / `lbu.idx` of `docs/isa_ext.md`, on GCC's `-S` output of every held-out program with
the manifests' own flags. On a Spike patched with the two instructions (`spike/patches/`), all 42 rewritten
builds exit 0 with captured output identical to the baseline: for the 38 Embench builds that is the
program's own `verify_benchmark()` accepting the result through `main`'s return value (Embench prints
nothing), for CoreMark the four captures are byte-identical including the CRC lines it checks against
built-in references. Measured saving: 1.68% of dynamic instructions (mean over builds; 1.81% suite-wide)
from 1,096 sites (994 shift-adds, 102 indexed loads), 0.09% of ELF .text bytes, 0.32% of the linked bytes
of application functions. Shift-add alone 1.13%, indexed load alone 0.99% (they share `slli ; add ; lw`
chains). The prediction at the rewriter's own level (same patterns matched on the baseline binaries' basic
blocks, application functions only) is 1.676% / 1.811% dynamic and 0.322% static, and measured equals
predicted on every build with the same 1,096 sites (instruction totals differ by 2 on one build, bytes by 2
on one build). At the key level the week-4 funnel scored (any shift amount, any load offset, libc included)
the same matcher predicts 1.81% on these binaries; the gap is 0.13 points of immediates the encodings do
not cover and 0.006 points from 330 newlib sites the rewriter cannot reach (240 of them in CoreMark's
printf path). The funnel's own per-key figures for the six A1/A2 keys sum to 2.27% before overlap
(`learned/out/funnel.tsv`); its eleven-key set was 2.26% (F15). GCC's own Zba route (`-march=rv32imc_zba`,
no rewriter) emits 1,513 `sh{k}add` and changes 2.07% of instructions on average but with a range of -6.5%
to +17.3% per program, because the compiler's code generation changes beyond the two-instruction sites.
**Why it matters.** This is the plan's "realised" step for the new-instruction route before any RTL: the
block-level matcher of week 4 is an exact predictor of what a rewriter achieves, the two encodings cost no
correctness, and the fusion route of week 6 has the same 1,096 sites to find (plus one pair split by a
branch-target label). The static side confirms F15: single-instruction fusion is worth 0.3% of application
bytes, so static size stays Track B's problem.
**Caveats.** "Identical output" is a self-check for Embench, not an output diff; a register-write diff of
the commit logs would be the stronger check. App-only bytes are linked function sizes; the wrapper's
pre-relaxation object sizes are up to 40% larger and give 0.29%. CoreMark's `Total ticks` is a saturated
constant under pk (`clock()`), so its timing lines carry no information either way. A misaligned `lw.idx`
would abort under pk (its emulation does not know custom-0); none occurred. The compressed forms `c.slli ;
c.add` already occupy 4 bytes, so the Zba rewrite saves no static bytes there; `lw.idx` replaces
`c.add ; c.lw` likewise. Found and fixed on the way (adversarial review and the first runs): the linker
inputs were placed before the objects (wikisort would not link), GCC's `-g` debug labels (`.LM`, `.LVL`,
`.LBB/.LBE`) ended basic blocks in the peephole and hid sites including the hottest ones (the `.LM` fix alone
added 72 sites and 0.5 points), gas takes the `.attribute arch` directive over `-march` so the directive
itself must name zba, and the app-only denominator was pre-relaxation object size.
**Reproduce.** `scripts/setup-toolchain.sh`, `spike/build.sh`, `spike/test/run.sh`; `rewrite/build.sh
{baseline,null,a1,a2,a1a2,zba-gcc}`; `rewrite/compare.py <variant>` -> `rewrite/out/compare_*.tsv`;
`rewrite/predict.py` -> `rewrite/out/predict_baseline.tsv`; summary in `rewrite/out/week5_summary.md`.

## F18. A dictionary of instruction sequences saves 2.3% of held-out static bytes under a realistic opcode budget, 5.6% with a whole quadrant; a 16-bit class never pays for the RVC quadrant it evicts (2026-11-02)

**Correction (2026-11-23, project review).** The headline dictionary size (N = 1024, 2.33%) was picked on held-out scores. The size that is best in-sample at one opcode is N = 256, which gives 1.99% of held-out static bytes (2.28% application-only, 3.05% dynamic). `encoding/out/dictionary_summary.md` says held-out is at or above in-sample in every row; it is below in three of eight. The decision (no expander hardware) is unaffected.

**Claim.** With canonical dataflow keys of 2-4-instruction windows as dictionary entries, each use encoded as
one codeword carrying the entry index, 5 bits per register role, a width class per immediate slot and the
branch or jump offset when the window ends in a control transfer, a dictionary trained on canonical
training code and scored by greedy non-overlapping cover on the held-out suite saves, at its best size
(N = 1024): 2.33% of static bytes (2.15% app-only, 3.18% of dynamic bytes) when codewords must fit one
major opcode (custom-0, 25 usable bits), and 5.56% (5.60% app-only, 7.12% dynamic) when a whole 32-bit
quadrant is assumed (30 bits, an upper bound no real encoding has). In bits per held-out instruction that is
22.2 and 21.3 against RVC's 22.7, 2.6% and 6.2% fewer; F16's single-instruction two-class recode reaches
20.8 (8.7% fewer) and its three-class code 18.9; the F13 context bound is 13.1. A 16-bit codeword class
(one RVC quadrant, 14 usable bits) was offered in every configuration and never worth keeping. N = 4096
helps nothing: at the custom-0 budget the 12 index bits leave room for 1,294 usable keys and the saving
falls to 1.4%. Held-out savings are at or above in-sample (1.9% and 4.8%), so the dictionary transfers;
the payload, not transfer, is the limit. The entries that carry weight are zero-fill store runs,
shift-then-add indexing, add-then-load, byte-copy bodies, compare chains and small-constant triples: Track
A's fusion families and the two-result class of F15.
**Why it matters.** It settles the plan's Track B question before any hardware: a fetch-stage dictionary
expander is worth 0.6 bits per instruction under a realistic budget, a quarter of what re-choosing RVC's
16-bit set alone would give (F16), and the 42% static headroom (F13) is context that no fixed dictionary of
sequences reaches either. Track B stays a measurement; no Yosys estimate of an expander in week 7
(`encoding/out/dictionary_summary.md`, decision note).
**Caveats.** Register payload is 5 bits per role and one width class for all immediate slots of an entry
(conservative: a 2-bit shift next to a 12-bit offset is charged 24 bits); the codeword budgets ignore how
the dictionary codewords would be distinguished from each other within the opcode beyond the index bits;
training is top-N by unconstrained saving refined by two rounds of realised-saving swaps, not an optimal
cover; windows never span a basic block. The first run left the key's dropped branch and jump offsets
unpaid and reported 5.3% and 11.2% with `mv ; jal`, `li ; jal` and `li ; beq` as the top entries: half of
the apparent value of a sequence dictionary on this corpus is call and branch targets, which a codeword
must carry. The 16-bit-class result rests on an all-or-nothing eviction of one RVC quadrant (2 bytes for
every held-out instruction encoded there); a finer-grained reuse of RVC's reserved or rarely used
codepoints is not modelled.
**Reproduce.** `.venv/bin/python encoding/dictionary.py` (about 25 minutes; needs `normalize/out/*.parquet`
and `baselines/out/canon_keys.parquet` regenerated by `scripts/rerun-analysis.sh`) -> `encoding/out/dictionary.tsv`,
`dictionary_entries_*.tsv`, summary in `encoding/out/dictionary_summary.md`.

## F19. Both Track A routes run on Ibex and match Spike commit for commit; on Embench the new instructions save 1.1% of cycles and fusion 0.9%, against 1.7% of instructions, because Ibex's 32-bit fetch port eats part of the saving (2026-11-09)

**Correction (2026-11-23, project review).** Two statements in the caveats are wrong. The simple system does not tie data bus errors to 0 (an unmapped address returns a decode error; only instruction errors are tied off), so a faulting fused load can be simulated, and it is not equivalent to the pair for every handler: the fault is reported at the first instruction of the pair (the `add`), so a handler that skips the faulting instruction then runs the load with the old register value, where on the unfused core it would skip the load. Equivalence holds for handlers that retry or abort. The fusion guard is a simulation-time `$fatal`, not an elaboration stop. Lockstep totals after the fixes of 2026-11-23 (generator extended, F23 note): 320/320, 903,176 commits, 20,507 fused pairs, 18,151 interrupts, 10,556 traps.

**Claim.** One RTL patch (`ibex/patches/0001-xrvlat.patch`, parameter `Xrvlat`) gives Ibex "small" Zba
shift-add, the custom-0 indexed loads, and decoder fusion of the same two families (the IF stage pairs the
head with the next instruction from a FIFO lookahead and pops both). Unit tests against the patched Spike
pass 320/320 over 40 random seeds: 868,880 commits compared one by one, including 20,544 fused pairs,
17,532 timer interrupts and 9,712 traps; the explicit instructions trap where the extension is off, also with fusion
on. Unmodified binaries are unaffected: CoreMark (9,008,951 cycles, -O2, 20 iterations) and all 38
Embench builds run cycle for cycle identically on the unmodified core and on the patched one with the new
instructions enabled; every configuration passes every Embench self-check and the CoreMark CRCs (228/228
Embench runs). On the timed region of Embench (benchmark() only, 38 builds), against the unmodified
binary on the unmodified pipeline:

| route | binary | cycles saved, mean (suite-wide) | retirements saved, mean |
|---|---|---|---|
| new instructions (x3) | rewritten a1a2 | 1.17% (1.12%) | 1.72% |
| decoder fusion (x4) | unchanged | 0.95% (0.91%) | 1.39% |
| GCC -march=rv32imc_zba (x3) | recompiled | 1.55% (1.60%), range -3.6% to +12.4% | |

The new-instruction route removes the same retirements as on Spike (week 5, F17: 1.68%; the timed region
excludes start-up). Fusion catches 83.1% of the executed sites (1,838,152 fused pairs against 2,212,933
executed rewritten sites) and saves exactly one cycle per fused pair; it misses pairs whose second half
has not yet been fetched when the first issues: with one 32-bit word fetched and one instruction issued
per cycle, two 32-bit instructions fuse only when the FIFO has run a word ahead (after a load or
multiply stall), a pair at a taken-branch target never fuses, and coverage is biased toward compressed
pairs that share a word. CoreMark -O2 with fusion: 8,977,591 cycles (-0.35%).

**Correction (2026-11-22, F26).** The explanation in the next paragraph is wrong. Per-site accounting over
five code layouts shows each site saves one cycle per instruction removed; cycles fall by a smaller percentage
than instructions because Ibex spends 1.65 cycles per instruction. The edn loss is the alignment of one loop
head and reverses on other layouts; the huffbench loss is the rewritten instruction itself landing unaligned
at a loop head (shown statically; that variant was not rerun on other layouts). The measured totals below
stand as one layout's.

**Why it matters.** It is the plan's week-6 gate (decoder and datapath, fusion detector, unit tests
against Spike, unmodified binaries still pass) and the first cycle numbers for research question 2. Both
routes deliver about two thirds of their instruction saving as cycles. The new-instruction route loses its
share to the fetch port: the rewrite turns `c.slli ; c.add` and `c.add ; c.lw` (4 bytes, two
instructions) into one 4-byte instruction, so the same bytes feed half the instructions and the 32-bit
fetch interface becomes the bottleneck. In huffbench -Os the rewrite removes 157,861 retirements and adds
155,243 fetch-wait cycles (6.6% fewer instructions, 0.07% fewer cycles); in edn -Os fetch waits rise by
206,956 and the program gets 3.0% slower. Fusion never adds a fetch stall (it fires only when both halves
are present), which is why it comes close with an unchanged binary. A 16-bit encoding for the new
instructions, or a wider fetch, is what would turn the remaining instruction saving into cycles.

**Caveats.** Comparing two binaries mixes the per-site saving with code layout: slre -O2 executes no
rewritten site yet runs 0.58% slower, its extra 23,200 fetch-wait cycles being alignment of loop heads,
and nettle -O2 builds move by ±0.2% the same way. The week-7 per-site measurement must separate the two.
Fusion coverage above 100% (sglib-combined -O2, wikisort) is pairs the rewriter cannot reach (newlib, a
label between the pair). `minstret` counts a fused pair once (`mhpmcounter13` counts the pairs). Fusion is
built and verified only for the 2-stage, PMP-less, prefetch-buffer configuration without Zcmp (others
stop at elaboration); debug single-step steps over a fused pair as one instruction and a trigger on the
second PC never fires. The simple system ties instruction and data bus errors to 0, so a fetch error on
the second half of a pair and a bus fault on a fused load (the one architectural difference: X is left
untouched, where the unfused pair would have written X = A + B) are reviewed, not simulated. Timing and
area are week 7: the lookahead adds a path from the instruction bus through both compressed decoders and
the matcher into the IF/ID register, roughly doubling the existing bypass-to-decompressor path, and the
fuse decision feeds back into the FIFO's pop logic. An adversarial review found no
input where fusion changes architectural state; it found that the hardware fused `mv X,B ; lw X,0(X)`,
which the rewriter does not touch (fixed: the fused add needs two non-zero sources), a test-runner path
that could pass on a Spike or compiler failure (fixed), and corner cases the generator never produced
(opcode near misses, A = B, x0 operands, `slli ; add ; lw` chains, a branch into the second
instruction; added). The numbers above are after the fix.

**Reproduce.** `ibex/patch.sh`; `XRVLAT=N ibex/build-sim.sh` for N in 0 3 4 7; `spike/build.sh`;
`SEEDS="$(seq 1 40)" ibex/test/run.sh`; `ibex/build-embench.sh V` for V in base, a1a2, zba-gcc;
`ibex/run-embench.sh base {orig,0,3,4}`, `a1a2 3`, `zba-gcc 3`; `python3 ibex/embench_summary.py`.

## F20. GCC's Zba code generation plus the rewriter's indexed loads saves 2.0% of Embench cycles on Ibex, the best route so far; a scan of further candidates finds one worth building, a scaled indexed load (2026-11-09)

**Correction (2026-11-23, project review).** The held-out scan is not a basis for selecting A4; F25 gives the training-side ranking. The caveat's "fetch-wait effect of F19" is superseded by F26 (branch-target alignment).

**Claim.** Compiling with `-march=rv32imc_zba` and then rewriting only `add ; l{w,bu} 0` into the custom-0
indexed loads (`ibex/build-embench.sh zba-a2`, run on x3) saves 1.95% of cycles over the 38 Embench builds
(1.96% suite-wide), against 1.55% for GCC's Zba alone and 1.17% for the rewriter alone (F19); retirements
fall 2.57% (Zba alone 2.04%). All 38 builds verify. The two halves add: GCC places sh{k}add better than the
peephole (nettle-aes Os 12.9%, where the rewriter found 3.0%), and the rewriter's indexed loads recover
the builds where GCC's Zba does nothing or loses (xgboost 0.0% to 6.4% Os and 4.1% O2, qrduino -1.1% to
+1.8% O2, slre O2 -1.0% to +0.8%). Range -3.59% (edn Os, unchanged from Zba alone) to +12.90%.

**Candidates.** `learned/candidate_scan.py` matches adjacent instructions in the 42 held-out baseline
builds against the Spike per-PC counts (an upper bound, about 1.3x high: it gives A1+A2 2.21% where Ibex
measures 1.72%). Mean % of dynamic instructions removed: scaled indexed load `slli k ; add ; l{w,bu} 0`
0.91 (one instruction beyond A1 per execution, so about 0.45 net, in 16 builds; it is also the form GCC
leaves as `sh{k}add ; lw` under Zba, which A2 cannot take); indexed load with a non-zero offset 0.19;
zext.h 0.15, sext.b 0.14, sext.h 0.05, andn/orn 0.03 (all Zbb, together about 0.35); indexed lh/lhu/lb
0.05; shift-add with shift 4..31 0.04. Fusion-only forms: `lui ; addi` 0.80 (23 builds, a 32-bit
constant that no 32-bit instruction can carry), `auipc ; addi` 0.08. Two-result forms, outside the
2026-11-02 decision: post-increment load 1.05, `mv ; mv` 0.64; load-op (two cycles on Ibex) 0.10. The
week-4 encoder clusters (F14) contributed no implementable candidate beyond A1 and A2.

**Caveats.** Huffbench Os loses most of GCC-Zba's gain once the indexed loads are added (4.35% to 1.11%),
the fetch-wait effect of F19; picojpeg O2 also drops (1.28% to 0.53%). Layout effects of F19 apply.
Candidate weights are single-pattern, unoverlapped and instruction counts, not cycles.

**Reproduce.** `ibex/build-embench.sh zba-a2`; `ibex/run-embench.sh zba-a2 3`; `python3
ibex/embench_summary.py`; `.venv/bin/python learned/candidate_scan.py` (-> `learned/out/candidate_scan.tsv`).

## F21. Zcmp, Ibex's own stack save/restore and paired moves, is a code-size feature on Ibex: it removes 1.0% of Embench retirements and 0.0% of cycles once fetch-wait noise is taken out (2026-11-09)

**Correction (2026-11-23, project review).** "0.0% of cycles" is the fetch-wait-corrected figure on one code layout (raw 0.29 to 0.39%); F26 shows single-layout differences of this size are inside the layout band, so read it as "no saving resolved".

**Claim.** The funnel's largest rejected family (F15, the explanation after F20) is function entry and exit:
runs of `sw r,s(sp)` and `lw r,s(sp)` plus paired argument moves. The standard Zcmp extension covers exactly
that (`cm.push`, `cm.pop`, `cm.popret`, `cm.mva01s`, `cm.mvsa01`), and the pinned Ibex implements it
(`RV32ZC = RV32ZcaZcbZcmp`, upstream's default; "small" builds Zca only). With Ibex's Zcb and Zcmp enabled on
the patched core (`IBEX_ZC=ZcaZcbZcmp XRVLAT=3 ibex/build-sim.sh`; base binaries run cycle for cycle as on
small x3, 38/38) and Embench compiled with `-march=rv32im_zca_zcmp`, all 38 builds verify. Retirements fall
0.99% (Zcb+Zcmp 1.02%); cycles fall 0.29% (0.39%), but net of the change in fetch-wait cycles
(`mhpmcounter4`) the saving is -0.02% (-0.00%), with no build outside -0.44..+0.17%. Ibex runs a push or pop
as one load or store per register per cycle, the cost of the instructions it replaces, so only fetch
traffic and the folded `addi sp` and `ret` remain, and those are within alignment noise. Code size is
where it pays: the benchmarks' own objects shrink 8.9% at -Os (Zcb+Zcmp 10.2%, up to 20.7%) and 0.1% at -O2
(Zcb+Zcmp 1.6%), because GCC emits Zcmp almost only when optimising for size (408 sites at -Os, 25 at -O2);
the whole Ibex ELF falls only 1.9% (2.7%) because newlib is not rebuilt. For scale, the learned sequence
dictionary saved 2.3% of held-out static bytes under a one-opcode budget (F18). On Spike (patched build,
`--isa=rv32imac_zcb_zcmp_zba_xrvlat`) zcmp, zcb-zcmp, zcmp-zba-a2 and zba-a2 each verify on all 42 held-out
builds; Zcmp executes 1.0% fewer instructions, matching Ibex's retirement count, and zcmp-zba-a2 3.55%. Added to the best route (`zcmp-zba-a2`), cycles are 2.16% raw and 2.04% net of fetch waits,
the same as zba-a2 alone (2.05% net).

**Reading.** The funnel was right that save/restore is the largest structure the one-instruction filter
throws away, and right that it is reachable only by sequencing; sequencing buys bytes, not cycles, on a
core with one memory port. Per-build raw cycle changes run from -3.8% to +5.3% (matmult-int -Os: 133
fewer retirements, 278k fewer fetch waits): a reminder that every two-binary comparison here needs the
fetch-wait column (F19 caveat).

**Reproduce.** `IBEX_ZC=ZcaZcbZcmp XRVLAT=3 ibex/build-sim.sh`; `ibex/build-embench.sh V` for V in zcmp, zcb-zcmp, zcmp-zba-a2;
`IBEX_ZC=ZcaZcbZcmp ibex/run-embench.sh V 3` for V in base, zcmp, zcb-zcmp, zcmp-zba-a2; `python3 ibex/embench_summary.py`
(second table); Spike: `rewrite/build.sh V` then `.venv/bin/python rewrite/compare.py V` for V in zcmp, zcb-zcmp, zcmp-zba-a2. `compare.py`
now masks the CoreMark lines derived from the tick count (pk's `clock()` is not a timer: the committed
baseline reads 0 ticks at -O2 and 2,147,480 at -Os, the Zcmp -Os build 89,000,068, which flips CoreMark's
"must run 10 s" warning and summary line; the CRC lines are identical) and falls back to the committed corpus
outputs when the local baseline run has been cleaned.

## F22. A second register write port is worth about 3% of Embench cycles at most on Ibex, and half of that is a load overlapped with an independent ALU operation, which needs no second port (2026-11-09)

**Correction (2026-11-23, project review).** The last row of the table ("same, only pairs of two 16-bit instructions") restricts the two-write-port merge, not the dual-issue row above it. The bound is a model with one calibration scalar, and "half" is a share of instructions, not of cycles. `two_port_bound.py` charges two ALUs for `addi X,k ; store -k(X)` (0.07 points).

**Claim.** `learned/two_port_bound.py` merges adjacent instructions inside basic blocks of the 42 held-out
builds (Spike per-PC counts) under explicit resource rules: two register read ports, one ALU (which on
Ibex "small" also forms addresses and branch targets; moves, li, lui and offset-0 addresses are free), at
most one memory access, no load-use, a 32-bit custom encoding (5 bits per register, the rest for
immediates), one cycle saved per merged pair (the built fusion's measured rate), and Embench cycles from each
build's Ibex CPI. Mean % of Embench cycles:

| merge rule | instr % (42) | cycle % (Embench) |
|---|---|---|
| built families (calibration; Ibex measured fusion 0.95%) | 1.68 | 1.18 |
| one write port, any one-result pair | 3.39 | 2.10 |
| two write ports | 9.22 | 5.77 |
| two write ports, no encoding limit (decoder fusion) | 11.84 | 7.25 |
| two write ports and a second ALU (pairwise dual issue) | 16.47 | 10.59 |
| same, only pairs of two 16-bit instructions (32-bit fetch) | 3.39 | 2.04 |

The second write port alone adds 3.68 points of cycles over a one-port merge, 2.96 after the calibration
(the model over-predicts the built fusion by 1/0.81); 1.11 if only two-compressed-instruction pairs can be
fetched in one cycle (the built fusion caught 83% of its pairs where only 40% were two 16-bit halves, so
the prefetch buffer usually has run ahead; the calibrated figure already carries that). Per build the
increment runs 0 to 7.8 points (median 3.9). Half the two-result weight (2.9 of 5.9% of instructions in
the top 40 forms) is a load followed by an independent ALU operation (`lw ; addi` 1.27%, `lh ; addi`,
`lw ; srli`, `lbu ; addi`, `lb ; addi`): on Ibex the load's data returns a cycle after the ALU result, so
the two writes fall in different cycles and one port suffices; what they need is issuing the ALU
operation during the load's wait, with the load fault kept precise. The rest is mostly move-plus-op
(`add ; add` is mainly `mv ; add`), paired increments and `add ; lbu` with a live sum.

**Reading.** An upper bound, not a design: every merge assumes the decoder can pair any legal two
instructions, every pair saves a full cycle (optimistic for loads and taken branches), and nothing is
said about area or timing. Even so, about 3% is the most the one-write-port constraint costs on this core,
the same order as everything built (2.0%), and the cheaper half of it is a load-shadow issue rule rather
than a register-file change. The dual-issue row shows where the larger numbers in F15 live: they need a
second ALU, i.e. a different core.

**Reproduce.** `.venv/bin/python learned/two_port_bound.py` (-> `learned/out/two_port_bound.tsv`,
`two_port_forms.tsv`).

## F23. The scaled indexed load (A4) lifts the best route to 2.3% of Embench cycles, and on the chain it also gives back the fetch-port loss of F19 (2026-11-09)

**Correction (2026-11-23, project review).** A4 had an RTL bug, found by review and fixed (`ibex_id_stage.sv`, patch regenerated): when a scaled indexed load crossed a word boundary, the second half of the split access was addressed with the shift-add operator again, `(addr << k) + 4` instead of `addr + 4`. It never occurred in Embench (every run would have trapped) and the lockstep tests could not see it (aligned addresses only; Spike traps on misaligned loads). `ibex/test/misaligned.sh` now checks `lh`, `lhu` and `lw` at every scale and byte phase against the chain on all three models (108 checks each, pass); the generator also emits x0 destinations and load-use, back-to-back and branch-after-load cases, which the 3-stage runs had barely exercised. All simulators were rebuilt and every measurement of F26 and F29 rerun on the fixed RTL.

**Claim.** A4 widens the custom-0 indexed loads to every width with a 2-bit scale, address
`(rs1 << k) + rs2` (docs/isa_ext.md A4; inst[27:26], A2's encodings unchanged). On Ibex it costs a decoder
case: the address goes through the adder with the Zba operand pre-shift that already exists. Unmodified
binaries run cycle for cycle as before on the rebuilt x3 (38/38) and x4; the Spike lockstep tests, which
now execute all five widths at all four scales plus nine must-trap neighbours of the encoding, pass
320/320 over 40 seeds; all 76 Embench runs verify. Mean over the 38 Embench builds on x3:

| route | cycles % | net of fetch waits | retirements % |
|---|---|---|---|
| rewriter a1a2 | 1.17 | 1.16 | 1.72 |
| rewriter a1a2a4 | **1.59** | 1.49 | 2.23 |
| GCC Zba + rewriter a2 (best before) | 1.95 | 2.05 | 2.57 |
| GCC Zba + rewriter a2a4 | **2.28** | 2.21 | 2.84 |

A4 adds 0.42 points to the rewriter route and 0.33 to the compiler route; 13 and 12 builds change. The
rewriter takes 33 static sites (24 `slli 2 ; add ; lw` chains, the rest `lhu`/`lh`), the compiler route 43
(35 `sh2add ; lw`, 5 `sh1add ; lhu`). Executed sites save 1.21 and 1.80 cycles each, more than the one
retirement they remove, because a chain of three compressed instructions (6 bytes) becomes one 4-byte
instruction: unlike A1 and A2 (4 bytes in, 4 bytes out), A4 reduces fetch traffic. huffbench -Os, F19's
worst fetch-bound case, gains 7.7% on the rewriter route (2.9% net of fetch waits) and 6.3% on the compiler
route.

**Correction (2026-11-22, F25, F26).** A4 was selected with a held-out scan; F25 re-derives it on training
code. Its cycle gain above its instruction gain on this layout was loop-head alignment, not a fetch-traffic
effect: over five layouts an A4 site saves 1.90 cycles for the 1.92 instructions it removes on average.

**Reading.** The held-out scan (F20) estimated about 0.45 points of instructions beyond A1; the measured
retirement gain is 0.51 points on the rewriter route and 0.27 on the compiler route (fewer executed
sites there: 330k against 638k). It is the first candidate whose cycle gain
exceeds its instruction gain, the direction F19 said a denser encoding would move. Range per build -2.89% to
+13.43% (compiler route); the negative tails are layout (qrduino -O2: 45 fewer retirements, -1.5%, 0.00%
net of fetch waits).

**Caveats.** Two-binary comparisons as in F19/F21. The unscaled `add ; l{b,h,hu}` forms are a handful of
sites. Fusion is not extended to the chain. Area and timing of the extra decode are week 7.

**Reproduce.** `spike/build.sh` (patch regenerated with `git diff HEAD`, so staged hunks are kept);
`spike/test/run.sh`; `ibex/patch.sh`; `XRVLAT=N ibex/build-sim.sh` for N in 0 3 4 7;
`SEEDS="$(seq 1 40)" ibex/test/run.sh`; `.venv/bin/python rewrite/test_peephole.py`;
`ibex/build-embench.sh a1a2a4`, `ibex/build-embench.sh zba-a2a4`; `ibex/run-embench.sh base 3`, `ibex/run-embench.sh a1a2a4 3`, `ibex/run-embench.sh zba-a2a4 3`;
`python3 ibex/embench_summary.py`; Spike: `rewrite/build.sh V` and `rewrite/compare.py V` for V in a1a2a4, zba-a2a4.

## F24. Why most frequent patterns cannot become one instruction: the compiler has already used every instruction the ISA offers, so what stays adjacent is independent work (2026-11-09)

**Correction (2026-11-23, project review).** Three statements are updated by later findings. The implementable list is fourteen candidates and 2.72% after the filter correction (F15), not eleven and 2.3%. The scheduler separates about half of the fusable pair weight (F8 correction), not 12%. And of the three causes only scheduling has been tested by switching it off (F29); the calling-convention and ISA-gap causes are a reading of the rejected and accepted lists, not controlled comparisons.

**Claim.** The funnel (F15) loses most of its weight to the single-result rule, and the reason is how the
code was produced, not a weakness of the search. Adjacent instructions in GCC output are frequent together
for three reasons, and only one of them yields a dependent pair:
1. **Scheduling.** GCC moves dependent instructions apart (a load's result is not used in the next slot when
   anything else can go there), so the dependent chains a fused instruction needs are broken up; F8's
   dataflow mining found 12% of the fusable weight already non-adjacent.
2. **The calling convention.** Prologues and epilogues save and restore callee-saved registers
   (`sw r,s(sp)` / `lw r,s(sp)` runs) and call sites marshal arguments (`mv ; mv`). This is mechanical,
   present in every function, and dominates the frequency counts: the top rejected candidates are the stack
   load pair (1.7% of dynamic instructions), the stack store pair (1.5%), their 3- and 4-long versions (about
   3%), `mv ; mv` (1.0%) and paired increments (0.5%), all with two or more results, two or more memory
   accesses or three register reads.
3. **Gaps in the ISA.** What stays adjacent and dependent is where RISC-V has no single instruction for a
   common operation: shift-add (A1) and register-plus-register addressing (A2, A4), the families built.
The base ISA's gaps are few, which is why the implementable list is short (eleven single-cycle candidates,
2.3% of instructions); the rest is independent work that a one-result, one-memory-port instruction cannot
absorb by construction. The contrastive encoder (F14) groups by what code looks like and knows nothing of
this budget, so its extra weight sits in the same rejected families: of its 40 candidates 2 passed (both
found by the baselines), 34 were rejected and 4 needed two results.

**Consequences measured.** The rejected weight is reachable only by a larger budget per instruction:
sequencing (Zcmp's push/pop, which Ibex runs one register per cycle and so buys 8.9% of -Os code size and
no cycles, F21), a second register write port (about 3% of cycles at most, half of it a load overlapped
with an independent ALU operation, F22), or a second ALU (pairwise dual issue, about 10% in the same model).

**Reproduce.** `learned/out/candidates.tsv` (`fail_reasons`, `sources`), `learned/out/hw_filter_summary.txt`;
F15, F21, F22.

## F25. Ranked on training code alone, the built families hold their places, and one implementable candidate was missed: a store with post-increment outranks the scaled indexed load (2026-11-22, rewritten 2026-11-23 after review)

**Claim.** The candidate scan that led to A4 (F20, F23) ran on the 42 held-out builds, which the held-out rule
forbids for selection. `learned/candidate_scan.py --set train` runs the same patterns over the 330 builds of
the ten training libraries (three Zephyr programs and the two TACLeBench programs of F10 left out) with the week-3 weighting: each library
is one unit, `trim` drops the pattern's largest library, robust means executed in at least 7 libraries with
none above 60%. Mean % of dynamic instructions removed, ranked by `trim`:

| pattern | lib % | trim % | libraries | status |
|---|---|---|---|---|
| `mv ; mv` | 1.06 | 0.83 | 10 | two results |
| A1 shift-add | 1.06 | 0.76 | 10 | built |
| store with post-increment `s* ; addi base` | 1.06 | 0.74 | 10 | **one result, one adder; not built** |
| scaled indexed load `slli ; add ; l* 0` | 0.89 | 0.65 | 10 | built (A4) |
| post-increment load `l* 0(base) ; addi base` | 0.89 | 0.58 | 10 | two results |
| A2 `add ; lw/lbu 0` | 0.61 | 0.46 | 10 | built |
| `auipc ; addi` | 0.38 | 0.31 | 10 | fusion only |
| load-op | 0.26 | 0.20 | 10 | multi-cycle |
| indexed load with offset | 0.22 | 0.17 | 10 | not built |
| `lui ; addi` | 0.21 | 0.16 | 10 | fusion only |
| wide shift-add, zext.h | 0.13, 0.11 | 0.08, 0.07 | 9, 10 | not built |
| andn/orn, other-width indexed loads, sext.h, sext.b, `lui ; load/store` | <= 0.11 | <= 0.03 | 1-10 | not built |

- The three built families are robust in all ten libraries and are three of the top six.
- The first version of this finding called the scaled indexed load "the first unbuilt single-result
  candidate". That was wrong. The store with post-increment (`sb r1,0(r0) ; addi r0,r0,1`, or the same written
  as `addi ; sb r1,-1(r0)`) writes one register and needs one adder, because the address is the old base; the
  week-4 filter had misfiled it as two-result (F15 correction) and the pattern list, drawn up during the
  held-out scan, did not contain it. On training it weighs more than the scaled load (0.74 against 0.65; the
  scaled load's figure is gross of the A1 site it contains). It is a byte-fill and byte-copy idiom of the C
  library: 96% of its weight is libc code and only six libraries execute it in their own code, so it is not
  robust on application code alone, where the built families are (98 to 99% application code, nine or ten
  libraries; F31). On the held-out suite it is small: 0.22% (21 builds; 0.37% under Clang).
- The post-increment load, with the offset-0 requirement the first version lacked, is 0.57, below both.

**Why it matters.** It states honestly what A4's selection rests on: the training ranking confirms it
afterwards, it did not produce it, and the same ranking would also have put a store with post-increment on
the list. Nothing built is displaced, and the missed candidate's held-out weight means the measured totals
would have moved by about 0.2 points of instructions at most.

**Caveats.** The sixteen original patterns were chosen while looking at the held-out scan; only the ranking is
training-side. The scan is the upper-bound matcher of F20 (no block boundaries, libc counted, patterns
overlap). `lui ; addi` weighs 0.16% on training against 0.80% on held-out. The store with post-increment was
not built or measured; the cost model scores it on the in-order cores only (F28).

**Reproduce.** `.venv/bin/python learned/candidate_scan.py --set train` (-> `learned/out/candidate_scan_train.tsv`);
without the option the held-out table is regenerated (it now has the store row and the offset-0 post-increment
load; the F20 rows are unchanged).

## F26. Per site, a new instruction saves exactly one cycle per instruction removed unless the site is a branch target; the rest of a two-binary difference is code layout, which alone moves a program by 2.2% (2026-11-22, rewritten 2026-11-23 after review)

**Claim.** The measurement F19 called for. `PROFILE=1` streams Ibex's instruction trace through a pipe into
`ibex/profile_trace.py`, which keeps one row per PC (retirements, cycles; a retirement is charged the cycles
since the previous one) for the timed region; its window totals are checked against `mcycle` and `minstret`
on every run. The rewriter labels every site (`--mark`; `--keep` gives the same compile unrewritten with the
same labels; code and data are byte-identical to the unlabelled builds). `ibex/site_profile.py` lines the
reference and the rewritten binary up instruction by instruction and splits the cycle difference, exactly,
into the sites, the instruction after each site, the rest of functions that execute a site, and functions
that do not. Everything is repeated on five code layouts (`--layout`: a 2-byte nop in front of about half
the functions, chosen by an independent hash per seed, never executed), 38 Embench builds each, on the RTL
of 2026-11-23.

| route, family | executed sites | cycles per site, mean (range over layouts) | % of cycles, mean over builds |
|---|---|---|---|
| new instructions: A1 shift-add | 897,927 | 0.940 (0.935 .. 0.951) | 0.44 |
| new instructions: A2 indexed load | 773,601 | 0.986 (0.934 .. 1.000) | 0.40 |
| new instructions: A4 scaled indexed load | 609,861 | 1.896 (1.847 .. 1.987) | 0.59 |
| new instructions, all sites | | | **1.43** (1.40 .. 1.45) |
| fusion: A1 pairs | 85% fused (81 .. 87) | 1.000 | 0.40 |
| fusion: A2 pairs | 67% (65 .. 68) | 1.000 | 0.26 |
| fusion: a pair inside an A4 chain | 74% (69 .. 87) | 1.000 | 0.22 |
| fusion: pairs the rewriter cannot label (libc, a label between) | 99% | 1.000 | 0.06 |
| fusion, all sites | | | **0.94** (0.90 .. 1.00) |
| indexed loads on GCC's Zba code: A2 | 626,029 | 0.983 (0.918 .. 1.000) | 0.35 |
| indexed loads on GCC's Zba code: A4 (`sh{k}add ; load`) | 339,743 | 0.990 (0.954 .. 1.036) | 0.17 |

Total cycles saved against the base binary on the unmodified core, mean over the 38 builds, layout-averaged
(range of the five per-layout means): rewriter a1,a2,a4 **1.50%** (1.35 .. 1.59), fusion **0.94%**
(0.90 .. 1.00), GCC Zba alone 1.71% (1.55 .. 1.85), GCC Zba plus the rewriter's indexed loads **2.31%**
(2.13 .. 2.48). Retirements removed: 2.23%, 1.39%, 2.04% and 2.84%. Without `nsichneu` and `statemate`, the
two programs that also exist in the training corpus by source (F10 correction): 1.68%, 1.05% and 2.58% for
the rewriter, fusion and the best route.

- **A site that is not a branch target saves exactly one cycle per instruction removed**: 1.000 for every
  family, on every layout, in every execution (about 1.6 million per layout), on both pipeline depths (F28).
- **A site that is a branch target** (27 to 33% of executions) also carries the alignment of its own first
  instruction. A 32-bit instruction that is jumped to and straddles a word boundary needs a second fetch,
  where the first of two 16-bit instructions did not: per instruction removed these sites save 0.78 (A1),
  0.95 (A2) and 0.96 (A4) on average, anywhere from 0.76 to 1.11 depending on the layout. That is the whole
  shortfall from one cycle per instruction, about 3% of the saving.
- **The instruction after a site** is unaffected when it is reached by falling through (zero cycles in every
  such execution). It can gain or lose a fetch cycle when it is itself a branch target whose alignment the
  site changed; in the scheduled builds that never happens (0 cycles over five layouts), in the
  scheduling-off builds of F29 it is -15,840 cycles over five layouts.
- **Fusion** saves exactly one cycle per fused pair and changes nothing else in any program on any layout
  (the cycle difference equals the fused-pair counter on every row, and fetch waits are unchanged): it is the
  only route whose effect is confined to its sites. What varies with layout is how many pairs it catches.
- **Layout.** Everything else is drift in instructions the rewrite did not touch: +0.08% averaged over
  builds (-0.04 .. +0.18 over layouts), but -3.1 .. +3.0% for single builds, because a site that changes
  size by two bytes flips the alignment of every later branch target in its function. Every such delta is a
  32-bit instruction at a branch target, a return address or a switch target whose half-word phase flipped.
  The unmodified program on the unmodified core moves by 2.15% on average between the five layouts (maximum
  minus minimum; median 1.8%, crc32 -O2 6.3%), all of it in fetch waits.

**Why it matters.** It corrects F19 and F23. The new-instruction route does not lose a third of its saving to
the fetch port. One cycle per removed instruction predicts 1.48% of cycles from 2.23% of retirements, because
the core spends 1.65 cycles per instruction; the sites deliver 1.43%. In F19's two examples the loss was
alignment: edn's 207,000 extra fetch waits are one loop head that reverses on other layouts, and
huffbench's is the rewritten instruction itself becoming an unaligned loop head (booked under the site here,
and measured on one layout only, in a variant not rerun). And it sets the resolution of every number in
this log: one program's 1 to 2% is inside the layout band; suite means over 38 builds move by about 0.1 to
0.25 points between layouts.

**Caveats.** Five layouts of one kind of perturbation (half-word phase per function); link order and data
placement are not varied. The first version of this finding used a layout hash that made seeds correlated;
the sweep was redone and the totals moved by under 0.1 points. The line-up re-aligns two to five functions
per layout whose linker relaxation differs between the two binaries; their odd instructions are reported as
`unaligned` (at most 0.5% of one build) and part of that leaks into `near`. The compiler route base ->
zba-gcc is a different compile and has totals only. Embench only.

**Reproduce.** `ibex/run-sites.sh` (builds, 25 profiled suite runs, the three splits per layout);
`python3 ibex/site_summary.py` (-> `ibex/results/embench/site_summary.tsv`, `sites_*.tsv`). One program:
`PROFILE=1 XRVLAT=0 ibex/run.sh build/embench/base-L0/O2/crc32.elf`.

## F27. Area and timing: the new instructions cost about 0.5% of the core and decoder fusion about 2.9%; fusion adds 0.7 to 1.1 ns from the instruction bus; the core's own maximum frequency is not resolved by this flow (2026-11-22, rewritten 2026-11-23 after review)

**Claim.** `synth/` re-drives lowRISC's own flow (sv2v 0.0.13, Yosys 0.71, ABC, Nangate45 at the commit
lowRISC pins, OpenSTA 3.2.0 with their constraints) on config "small" as simulated (flip-flop register
file, Zca only; their script fixes the latch register file and Zca+Zcb+Zcmp, under which our fusion guard
disables fusion). Fourteen configurations, flat at two ABC delay targets, plus hierarchical runs. Gate
equivalents (GE, NAND2_X1 = 0.798 um^2). All numbers are on the RTL of 2026-11-23 (F23 note).

| configuration | flat GE vs x0, mean (range) | hier GE vs x0 | shortest clock, all groups | instr bus -> register |
|---|---|---|---|---|
| x0, patched, all off | 30,838 (absolute) | 32,787 (absolute) | 3.26 ns | 1.16 ns |
| unmodified Ibex (same logic) | +147 (+74 .. +220) | | 2.89 | 1.17 |
| pre-A4 patch, all off (same logic) | +327 (+298 .. +357) | | 3.05 | 1.23 |
| A1, Zba shift-add (x1) | +362 (+269 .. +454) | +177 | 3.19 | 1.16 |
| A2, lw.idx / lbu.idx (pre-A4 patch) | +184 (+54 .. +315) | | 3.18 | 1.17 |
| A2 + A4, all widths, scaled (x2) | +465 (+417 .. +513) | +183 | 3.24 | 1.22 |
| new-instruction route (x3) | +361 (+332 .. +390) | **+200 (0.61%)** | 3.39 | 1.20 |
| decoder fusion (x4) | +1,088 (+1,082 .. +1,095) | **+944 (2.88%)** | 3.07 | **1.87** |
| both routes (x7) | +1,094 | +945 | 3.67 | **2.26** |
| scale: RV32B balanced | +2,352 (7.6%) | | 3.40 | 1.23 |
| scale: RV32B full | +5,293 (17.2%) | | 3.69 | 1.20 |
| scale: Zcb + Zcmp (F21) | +1,101 (3.6%) | | 3.29 | 1.20 |
| scale: writeback stage (3-stage) | +1,153 (3.7%) | | 3.22 | |
| 3-stage with new instructions, vs 3-stage | +268 (+170 .. +366) | | 3.40 | |

- **Area noise.** Three sources that are the same logic (unmodified Ibex, the patch with everything off, the
  older patch with everything off) differ by up to 357 GE flat (1.2%), and a one-line RTL change that cannot
  affect x0 moved x0 itself by 135 GE between two runs of this matrix. Flat, the new instructions (+184 to
  +465) are not resolved; fusion (+1,088) is. ABC returns the same netlist for delay targets of 1500, 2000 and
  2500 ps, so the range in the table is two draws, a lower bound on the noise.
- **Area, by module.** With the hierarchy kept the touched modules give the cost: A1 is +111 GE in the ALU (the
  operand pre-shift) and +30 in the decoder; the indexed loads reuse the pre-shift for A4's scale, so all
  three families cost +111 and +54, **165 GE or 0.50%**, in touched modules. Fusion is a second compressed
  decoder (+341), the fetch FIFO's lookahead and double pop (+272), the matcher in the IF stage (+154), the
  shift-add path it needs (+111) and decode (+61), **939 GE or 2.87%**. Modules the patch does not touch are
  not bit-identical as first claimed: the CSR block comes out +54 and the load-store unit -18 in x1 to x3
  from mapping order alone, so each total carries about +/-50 GE.
- **Timing.** "Shortest clock" is found by bisection with every path group meeting lowRISC's constraints
  (their I/O budgets scale with the period). The three same-logic sources span 2.89 to 3.26 ns, 12%, and
  the fusion core comes out faster than x0 in this draw; in the previous run of the same matrix x0 was
  0.25 ns faster and fusion 0.4 ns slower. **Neither route's effect on the core's maximum frequency is
  resolved**: the first version's "8 to 14%" for the new instructions and "a third" for fusion were mapping
  noise plus a period formula valid for one path group only. A static look at the adder's input (review)
  puts the pre-shift's real cost at about 0.1 to 0.2 ns ahead of the adder, inside that band.
- **The instruction bus.** What is resolved is the path from the instruction bus to the first register:
  1.16 to 1.23 ns in every configuration without fusion (same-logic spread 0.07 ns), 1.87 ns with fusion and
  2.26 ns with both routes, in both runs of the matrix: +0.7 to +1.1 ns for the lookahead through both
  compressed decoders and the matcher, as F19 expected. Every configuration meets lowRISC's 250 MHz target
  with their input budget (instruction valid at 30% of the clock); if the instruction arrives at 50% of the
  clock, x7 fails (-0.26 ns) and x4 has 0.13 ns left where the others have 0.8.

**Why it matters.** It prices research question 2. On the same binaries (F26) the new-instruction route costs
0.5 to 0.6% of area for 1.4% of cycles and fusion 2.9% for 1.0%: about 0.4% and 3% of area per point of
cycles, **seven times** apart. Fusion also spends 0.7 to 1.1 ns of the one input an integrator controls
least, which is a constraint on the memory, not on the core. Both are small against options Ibex already
ships (RV32B balanced 7.6%, Zcmp 3.6%). Whether either costs clock frequency this flow cannot say.

**Caveats.** Yosys and ABC, not a commercial flow: no placement, no wire load, chaotic mapping with weak timing
optimisation; a flow with real timing closure is needed for the frequency question. Flat netlists carry
generated instance names. MHPMCounterNum is 0 (no event counters). Fusion is A1 and A2 only (no A4 chain, by
decision). A2 alone is separable only through the older patch and is within noise. Per-candidate cell deltas
are per family, not per pattern. Riedel et al. (plan reference [15]) used a commercial tool, so no comparison.

**Reproduce.** `synth/setup.sh` (tools, library, OpenSTA, the pre-A4 tree); `synth/all.sh`;
`.venv/bin/python synth/summary.py` (-> `synth/results/{summary,area,modules}.tsv`). One configuration:
`XRVLAT=4 synth/run.sh x4`; `STA_ONLY=1` re-times an existing netlist.

## F28. The ranking of candidates barely depends on the core: the three built families are the top three on all five cores, and only the tail reorders on out-of-order models (2026-11-22, rewritten 2026-11-23 after review)

**Claim.** Research question 3. `costmodel/model.py` scores the seventeen patterns of the training-ranked list
(F25) on one set of programs and counts (the 38 Embench builds as they run on Ibex, per-PC retirement counts
of the timed region) for five cores, as mean % of a program's cycles saved:

- **ibex2, ibex3** (measured): Ibex "small" with 2 and 3 pipeline stages. The per-PC profile gives the cycles
  each instruction of a site costs on that core; merging the site saves the cycles of all but its anchor (the
  memory access, else the last instruction), at most one cycle per absorbed retirement. On the 3-stage core
  the rewritten suite was also measured directly (layout 0): the same cycles per site as on the 2-stage core,
  to the cycle, 1.78% of cycles against 1.59% because the 3-stage core needs 13.7% fewer cycles (CPI 1.42
  against 1.65). The new instructions pass the Spike lockstep tests there (160/160, 40 seeds, with the
  load-use and back-to-back cases added on 2026-11-23) and unmodified binaries run cycle for cycle the same.
- **rocket, p470, nanhu** (models): llvm-mca 23.1 with `rocket-rv32` (5-stage in-order), `sifive-p470` (3-wide
  out-of-order) and `xiangshan-nanhu` (6-wide). Each executed basic block is run as a loop to steady state, a
  program is the count-weighted sum, and a candidate's saving is the change when its sites become one real
  instruction (Zba, Zbb, T-Head's indexed loads).

| candidate | ibex2 | ibex3 | rocket | p470 | nanhu |
|---|---|---|---|---|---|
| A1 shift-add | 0.77 #1 | 0.86 #1 | 0.71 #1 | 1.16 #1 | 1.12 #1 |
| A2 indexed load | 0.70 #2 | 0.78 #2 | 0.68 #2 | 1.00 #2 | 0.83 #3 |
| A4 scaled indexed load | 0.58 #3 | 0.64 #3 | 0.38 #3 | 0.86 #3 | 0.85 #2 |
| `lui ; addi` | 0.53 #4 | 0.60 #4 | 0.16 #4 | 0.36 #4 | 0.10 #5 |
| post-increment load (two results) | 0.44 | 0.53 | 0.46 | not scored | not scored |
| `mv ; mv` (two results) | 0.38 | 0.43 | n/a | n/a | n/a |
| store with post-increment | 0.16 | 0.18 | 0.16 | not scored | not scored |
| indexed load with offset | 0.13 #5 | 0.14 #5 | 0.15 #5 | 0.15 #6 | 0.07 #7 |
| zext.h | 0.10 #6 | 0.12 #6 | 0.06 #7 | 0.22 #5 | 0.30 #4 |
| sext.b | 0.10 #7 | 0.11 #7 | 0.12 #6 | 0.00 #12 | 0.00 #11 |
| the other five common candidates | <= 0.04 | <= 0.05 | <= 0.03 | <= 0.06 | <= 0.08 |

Ranks are among the twelve candidates every core can score. Spearman rank correlation with ibex2, with a
bootstrap over builds (2,000 resamples, 90% interval): ibex3 +1.00 [0.99, 1.00], rocket +0.94 [0.89, 0.99],
p470 +0.85 [0.73, 0.99], nanhu +0.80 [0.61, 0.94]. Shift-add is in the top three in 95 to 100% of resamples on
every core, the indexed load in 84 to 100% and the scaled indexed load in 69 to 88%.

**Reading.** The answer to research question 3 is mostly no. The three families chosen on a 2-stage
microcontroller core are the top three on a deeper in-order core and on both out-of-order models, with
shift-add first everywhere. What changes is the tail and the reason: out of order they pay by shortening
dependent chains and freeing a slot in a narrow machine, so `lui ; addi` (no dependence to shorten) drops and
the extension idioms move (zext.h up, sext.b to nothing). The 3-wide core gains the most and the 6-wide core
gains little where a loop-carried chain bounds a block.

**Corrections to the first version (2026-11-23).** It reported rank correlations of 0.59 and 0.51 on the
out-of-order models, a post-increment load that went "from third to last", and shift-add at 1.42% on rocket.
All three were artefacts. LLVM schedules T-Head's post-increment load with one latency for both results, so
the bumped pointer arrives with the load data four or five cycles later; neither modelled core implements the
instruction, and with the pointer update free the score is +0.5 to +0.7, so the form is now not scored out of
order. Without it the correlations are 0.85 and 0.80. `rocket-rv32` has no scheduling data for Zba and
llvm-mca was dropping the instruction, which doubled A1's score there; it now gets an `add` as stand-in and
nothing is skipped. The Ibex rule credited stall and branch-target cycles to absorbed instructions and is
capped at one cycle each. The post-increment load pattern accepted any offset (F25).

**Caveats.** llvm-mca has no fetch stage, branch prediction or cache and treats every block as its own loop;
the out-of-order models are RV64 cores fed RV32 code, and they are models, not measurements. Substitutions
without a real equivalent (offset indexed load as offset 0, wide shift-add as sh3add, `lui ; addi` as one ALU
micro-op) are stated in the script; load-op and `mv ; mv` have none. Scores are per pattern, alone and
overlapping: the chain contains an A1 and an A2 site, and with chain sites taken out A1 and A2 are about 0.5
and 0.4 on Ibex, level with A4, so "shift-add first" is a statement about patterns scored one at a time.
The candidate list is sixteen hand-written patterns plus the store found in review, not the output of the
learned generator. Benefit only: area exists for the built families alone (F27).

**Reproduce.** `IBEX_WB=1 XRVLAT=0 ibex/build-sim.sh`; `IBEX_WB=1 XRVLAT=3 ibex/build-sim.sh`;
`IBEX_WB=1 SEEDS="$(seq 1 40)" ibex/test/run.sh`; `IBEX_WB=1 PROFILE=1 ibex/run-embench.sh base-L0 0`;
`IBEX_WB=1 PROFILE=1 ibex/run-embench.sh a1a2a4-L0 3`; `IBEX_WB=1 ibex/run-embench.sh base-L0 3` (the 38/38
check); `python3 ibex/site_profile.py base-L0 0-wb a1a2a4-L0 3-wb`; `.venv/bin/python costmodel/model.py`;
`.venv/bin/python costmodel/rank.py` (-> `costmodel/out/{per_build,scores,ranks}.tsv`). Needs LLVM
(`brew install llvm`) for llvm-mca.

## F29. The compiler decides how much there is to fuse: with GCC's instruction scheduling off the same hardware saves 3.4% of Embench cycles instead of 2.3%, the gain concentrated at -O2 and in a few programs; the families persist under Clang (2026-11-22, rewritten 2026-11-23 after review)

**Claim.** Three experiments on the held-out Embench suite, same sources, same hardware.

*1. Less optimisation, and single passes off* (`rewrite/compiler_experiment.sh`; Spike instruction counts; 19
programs per row, every rewritten build passes its self-check):

| GCC setting | instructions executed | removed by the rewriter (a1, a2, a4): mean / median per program | static sites |
|---|---|---|---|
| -O0 | 197.5M | 4.64% / 2.38% | 855 |
| -O1 | 76.0M | 3.58% / 1.65% | 605 |
| -Os | 78.0M | 2.77% / 1.81% | 513 |
| -O2 | 61.0M | 1.67% / 0.25% | 515 |
| -Os, both scheduling passes off | 78.0M | 4.05% / 2.14% | 574 |
| -O2, both scheduling passes off | 59.8M | 3.75% / 0.38% | 637 |
| -Os, first pass off (`-fno-schedule-insns`) | 78.0M | 2.77% / 1.81% | 513 |
| -O2, first pass off | 59.8M | 3.01% / 0.38% | 569 |
| -Os, second pass off (`-fno-schedule-insns2`) | 78.0M | 4.05% / 2.14% | 574 |
| -O2, second pass off | 61.0M | 1.69% / 0.07% | 510 |
| -Os, induction-variable optimisation off (`-fno-ivopts`) | 83.4M | 4.43% / 2.37% | 560 |
| -O2, induction-variable optimisation off | 68.8M | 2.65% / 1.16% | 592 |
| -Os / -O2, `-mtune=sifive-e20` (a 2-stage microcontroller core) | 78.0M / 60.7M | 2.77% / 1.68% (mean) | 513 / 517 |
| -Os / -O2, `-mtune=size` | 77.7M / 59.9M | 2.59% / 1.64% | 508 / 499 |
| -Os / -O2, `-mtune=generic-ooo` | 77.7M / 60.1M | 2.59% / 1.64% | 514 / 504 |
| -Os / -O2, `-mtune=sifive-7-series` (dual-issue in-order) | 78.9M / 62.4M | 1.47% / 0.91% | 458 / 457 |

- The less the compiler does, the more the instructions find, but the unoptimised program is the loss: -O0
  executes 3.2 times the instructions of -O2 and the rewriter returns 5% of them; without ivopts the -O2
  programs run 13% more instructions (edn 47%) for 1 point more.
- Scheduling is different: switching it off leaves the instruction count unchanged at -Os and 2% lower at
  -O2, and the mean saving rises from 2.77 to 4.05% and from 1.67 to 3.75%. At -Os the whole effect is the
  second pass (the first does not run there); at -O2 it is mostly the first, and both together give more
  than either.
- The gain is concentrated. Static sites rise by 12% (-Os) and 24% (-O2), not twofold; the median program
  barely moves; at -O2 three programs carry nine tenths of the increase (nettle-aes 0.25% to 16.8%, xgboost
  5.2% to 19.9%, aha-mont64 3.0% to 7.5%), eleven of nineteen change by under 0.05 points, and one gets worse
  at -Os (md5sum 5.2% to 2.6%). It is the executed sites that double at -O2 (2.02M against 0.90M shift-adds),
  because the pairs the scheduler splits sit in hot loops.

*2. In cycles, on Ibex* (`XTAG=nosched ibex/run-sites.sh`, the per-site accounting of F26, five layouts, 38
builds, all verify). Mean % of cycles saved against the ordinary base binary on the unmodified core,
layout-averaged (range of the per-layout means):

| route | scheduled (F26) | both scheduling passes off |
|---|---|---|
| plain compiler, no new hardware | 0 | **0.75%** (0.61 .. 0.86) |
| decoder fusion, binary otherwise unchanged | 0.94% | 2.42% (2.27 .. 2.54) |
| rewriter a1, a2, a4 | 1.50% | 3.25% (3.04 .. 3.39) |
| GCC Zba + rewriter a2, a4 (best route) | 2.31% | **3.45%** (3.28 .. 3.66) |

- The flag alone is worth 0.75% of cycles on this core, 0.57% net of fetch waits: 1.44% at -O2 (1.21 .. 1.67)
  and 0.04% at -Os; the median build gains 0.07%, the worst loses 0.14% (depthconv -Os) and the best gains
  8.5% (xgboost -O2); 24 of 38 builds are within 0.3% either way.
- On the same hardware the rewriter then removes 2.55% of its own base's cycles (1.50% scheduled) and
  fusion 1.70% (0.94%): each site still saves exactly one cycle per instruction removed away from branch
  targets, and there are more executed sites.
- No tuning target does the same job. Telling GCC it is compiling for a 2-stage microcontroller core
  (`-mtune=sifive-e20`), for size or for a generic out-of-order core leaves the sites where the default leaves
  them (experiment 1, last rows), and tuning for a dual-issue core separates more of them (0.91% at -O2, half
  the default). So the separation is not a mis-tuned pipeline model that the right `-mtune` would fix: GCC's
  scheduler reorders dependent pairs under every cost model it ships, more so where it expects two
  instructions per cycle. The first version of this finding guessed at a load-use penalty; that is withdrawn.
  The measured statement is that this core loses nothing on average by switching the scheduler off, and that
  only the explicit flags expose the sites.

*3. Another compiler* (`rewrite/build.sh clang`, LLVM 23.1 with the project's newlib; all 42 held-out builds
pass; `learned/candidate_scan.py --root rewrite/out/clang`). Clang's code executes 4.6% fewer instructions per
build and is 3.0% larger. Mean % of dynamic instructions removable, GCC / Clang: shift-add 1.14 / 0.90, indexed
load 1.07 / 0.91, scaled indexed load 0.91 / 0.71, `lui ; addi` 0.80 / 0.91, `mv ; mv` 0.64 / 1.15,
post-increment load (offset 0) 0.78 / 0.22, store with post-increment 0.22 / 0.37, zext.h 0.15 / 0.03, sext.b
0.14 / 0.00. The three built families are within a quarter of their GCC weight under an unrelated compiler:
they are gaps in the ISA. The post-increment load and the extension idioms are mostly how GCC writes loops
and casts.

**Why it matters.** It is the project's main lesson as a measurement. What a fused or new instruction is
worth is set jointly with the compiler: the same three families deliver 2.3% of cycles with GCC as shipped
and 3.4% with one pass group off; about half of the fusable pair weight in the training corpus is split by
the scheduler (F8 correction); and what survives a second compiler is the short list of true ISA gaps. An
instruction-set extension evaluated on binaries from a compiler that does not know about it is undercounted.

**Caveats.** The cycle gain from the flag is real on average and small or absent for most programs; it is
an -O2 effect carried by a few hot loops. Why the scheduler separates the pairs was not traced inside GCC. Experiment 1
counts instructions on Spike including libc, which is not recompiled. The Clang comparison is the
upper-bound scan of F20, not a rewrite; Clang's Zba code generation was not measured. Embench only (held out,
scoring only); the first version of this finding quoted one layout (3.44%) and called the scheduler's effect
"half the sites" without the qualifications above.

**Reproduce.** `rewrite/compiler_experiment.sh` (-> `rewrite/out/compiler_experiment.tsv`);
`XFLAGS="-fno-schedule-insns -fno-schedule-insns2" XTAG=nosched ibex/run-sites.sh`;
`python3 ibex/site_summary.py nosched` (its "vs ordinary base" rows are the table of experiment 2);
`rewrite/build.sh clang`; `.venv/bin/python learned/candidate_scan.py --root rewrite/out/clang`.

## F30. ARISE's three metrics, final table: found, implementable, built and measured (2026-11-22, revised 2026-11-23)

**Claim.** The plan's benchmark-score deliverable in one place. % saved, mean over builds; Embench-IoT has 19
programs in the pinned tree (the proposal's 22 is ARISE's count), and the held-out suite adds CoreMark (42
builds at -Os and -O2).

| set | selected on | static size | dynamic size | dynamic instructions |
|---|---|---|---|---|
| ARISE, paper (LLVM -Oz, 22 programs) | the benchmark | 1.48 | 3.84 | 7.39 |
| ARISE reimplemented, strict / permissive (F9) | the benchmark | 1.10 / 1.62 | 3.01 / 4.31 | 4.21 / 5.36 |
| the same | training, applied held-out | 0.51 / 0.86 | 0.67 / 0.50 | 2.13 / 1.81 |
| all candidates found by the baselines (277 keys, F15, F31) | training | 15.9 (13.6 app-only) | 11.8 | 21.1 |
| plus the learned encoder's clusters (584 keys) | training | 17.2 (15.2) | 14.9 | 25.6 |
| implementable in one cycle, corrected filter (14 keys, F15, F31) | training | 0.48 (0.90) | 1.41 | 2.83 |
| built, rewriter a1,a2 (measured, Spike) | week-4 list | 0.09 | 0.80 | 1.68 |
| built, rewriter a1,a2,a4 | see F25 | 0.11 | 1.28 | 2.17 |
| built, GCC Zba + rewriter a2,a4 | see F25 | 0.21 | 1.66 | 2.87 |
| the same, on Ibex, Embench only, five layouts | | | | 2.84 retirements, **2.31 cycles** (F26) |
| the same with GCC's scheduling off, five layouts (F29) | | | | 4.33 retirements, **3.45 cycles** |
| for scale: Zcmp alone / with Zcb (F21) | standard | 0.89 / 1.33 | 0.70 / 3.91 | 1.00 / 1.00 |

Static size for the built rows is the whole ELF's `.text` (libc included, not rebuilt); the week-5 figure of
0.32% (F17) was application bytes only. The implementable row is the filter's set, not what was built: it
contains the store with post-increment and three shift-or and extension forms that were never built, and
the built set contains indexed-load widths the filter's list does not.

**Reading.** The learned generator finds slightly more than the discrete baselines (25.6 against 21.1% of
dynamic instructions) and nothing more that is implementable, and its validation gate holds only where the
discrete key already exists in training (F14 correction): research question 1 is answered no. About a tenth
of what is found can be built under a one-result, one-cycle budget; what is built delivers its instruction
count and, on Ibex, one cycle per instruction removed. Selecting on the benchmark overstates by 2 to 4.5
times for the strict generator (1.7 to 3.4 with alias variants folded; 8.6 times for the permissive
generator's dynamic size, F9). The route to more is the compiler (F29) or a larger hardware budget (F21, F22).

**Caveats.** The learned generator has no in-sample row and no 16-instruction selection: it was trained on the
training libraries only and is represented by an upper-bound key set. Rows mix an upper-bound matcher (found,
implementable) with measured rewrites (built). Two of the 21 held-out programs share source with training
(F10 correction); F26 gives the Ibex figures without them (2.58% for the best route).

**Reproduce.** `baselines/arise.py [--permissive]`, `learned/hw_filter.py`, `learned/funnel.py` (inputs:
`normalize/out/*.parquet` and `baselines/out/`, regenerated by the normalize and baselines stages,
for example `scripts/rerun-analysis.sh`); `.venv/bin/python rewrite/arise_metrics.py` (-> `rewrite/out/arise_metrics.tsv`);
F26, F29 for the Ibex rows.

## F31. Retrained without the two overlapping programs, and with robustness judged on application code: no result changes (2026-11-24)

**Claim.** The review found two held-out Embench programs in the training corpus under other names (F10) and a
robustness flag that libc code satisfies by construction (F7). Both are now handled at the source and the
whole analysis pipeline was rerun from the corpus (`scripts/rerun-analysis.sh`, two hours): TACLeBench
`petrinet` and `statemate` are on `normalize/exclude.tsv` (330 training builds, 42 held out, 10 excluded), and
`baselines/ngram.py` reports, beside the original flag, the share of a pattern's weight that comes from
application functions and the number of libraries whose own code executes it (`app_share`,
`n_libs_exec_app`, `robust_app`), carried into `learned/out/candidates.tsv`.

| result | before | after retraining |
|---|---|---|
| ARISE strict, in-sample / train-selected held-out (static, dyn size, dyn count) | 1.10 3.01 4.21 / 0.51 0.67 2.13 | unchanged |
| fusable pair weight that is non-adjacent (F8) | 49.4% | 49.5% |
| headroom, bits per held-out instruction with context, static / dynamic (F13) | 13.14 / 13.88 | 13.22 / 14.02 |
| the same on application code only | 12.95 / 13.89 | 13.15 / 14.04 |
| novel held-out window forms seen by the encoder gate (F14) | 18,321 | 18,877 |
| encoder exact / family agreement, favourable subsets | 0.723 / 0.843 | 0.731 / 0.844 |
| the same over all novel forms | 0.318 / 0.540 | 0.314 / 0.541 |
| family agreement where the family is known and the key is new (gate 0.80) | 0.706 | 0.718 |
| found, all candidates: static / app static / dyn bytes / dyn count (F15) | 15.79 13.67 11.83 21.12 | 15.87 13.64 11.78 21.08 |
| implementable in one cycle (14 keys) | 0.48 0.88 1.39 2.72 | 0.48 0.90 1.41 2.83 |
| genuinely two-result | 0.76 1.29 1.67 4.23 (15 keys) | 0.76 1.28 1.67 4.23 (14 keys) |
| found plus encoder clusters | 17.10 14.79 14.12 24.32 (425 keys) | 17.16 15.18 14.92 25.57 (584 keys) |
| two-class / unlimited code lengths, static bits (F16) | 20.77 / 16.95 | 20.78 / 16.98 |
| dictionary, one opcode, N = 256 / 1024, held-out static (F18) | 1.99 / 2.33 | 1.99 / 2.33 |
| training-side ranking of the candidate scan (F25) | A1 0.76, store 0.73, scaled load 0.65, A2 0.46 | 0.76, 0.74, 0.65, 0.46 |

- The overlap helped the context model slightly: without the two training programs a held-out instruction
  costs 0.08 bits more (static) and 0.14 more (dynamic), and 556 more held-out window forms are novel. That
  is the whole measurable effect of the leak. The redundancy figure of F13 becomes 41.9% / 42.9%.
- The encoder's verdict is the same on the retrained model: it fails the exact gate, and where it could add
  something (family known, key new) it scores 0.72 against the 0.80 gate. The cluster row grows because the
  clusters now come from this run's embedding (the earlier ones came from a different encoder run, v1) and
  admit more keys; the implementable set is unchanged by them.
- Robustness on application code: of the top 25 two-instruction patterns by trimmed weight, 20 are robust
  judged on application code alone and four are mostly library code (word fill `sw;sw`, byte copy
  `lbu;addi`, `sb;bne`, and the store with post-increment `addi;sb`). Among the implementable candidates the
  built families are 98 to 99% application code and execute in nine or ten libraries' own code; the store
  with post-increment is 4% application code and is not robust there. The original flag is kept for
  selecting candidates, because libc is in every binary; the new columns say which candidates rest on it.

**Why it matters.** It closes the two open items of the review with a rerun rather than an argument, and it
is the state to cite: every week 2 to 5 number in the "after" column, the Ibex results
of F26 to F29 untouched (they do not depend on training).

**Caveats.** One training run per model, as before; the encoder's numbers move by about 0.01 between runs of
the same configuration. The earlier findings keep their original numbers with correction notes; this table
supersedes them where they differ.

**Reproduce.** `scripts/rerun-analysis.sh` (log in `scripts/rerun-analysis.log`); the stages can be run
separately with `STAGES="normalize baselines learned encoding"`.

## F32. Loosening the filter to multi-cycle macro-instructions raises the datapath ceiling from 2% to 5-9% of cycles on Ibex as built, but almost none of the gain fits a 32-bit encoding (2026-11-24)

**Question.** The week-4 filter keeps a window only if it can be one instruction with one result in the time of
a single instruction. Is that too strict: what if a fused instruction may take two, three or four cycles
and write more than one register, one per cycle?

**Claim.** `learned/multicycle_bound.py` asks the datapath directly. For every run of 2 to K adjacent
instructions inside a basic block of the 38 Embench builds, it finds by exhaustive search the fewest cycles
Ibex "small" could execute the run in as one micro-sequenced macro-instruction, given one ALU operation, one
memory access (two cycles each, as measured), one register write and two register reads per cycle; runs are
chosen without overlap to maximise the saving, weighted by execution counts from the per-PC profiles.
Mean % of measured cycles saved (upper bound):

| allowed | K = 2 | K = 3 | K = 4 |
|---|---|---|---|
| today's rule (one result, one access, two sources, 32-bit, no slower than one instruction) | | | **1.96** |
| as built, no slower than one instruction | 5.39 | 5.87 | 5.87 |
| as built, up to one cycle longer | 5.39 | 6.88 | 7.53 |
| as built, up to two cycles longer | 5.39 | 7.06 | **8.91** |
| as built, same, but one 32-bit encoding (three registers, immediates fit) | 4.14 | 4.57 | **4.81** |
| with a second register write port, any length | 7.65 | 10.57 | 11.29 |
| with a second write port and a separate address adder | 7.65 | 11.34 | **12.01** |
| the last row under one 32-bit encoding | 4.88 | 5.81 | 5.84 |

- **Calibration.** The same model gives 1.96% for today's rule, where the built families measure 1.50% (F26):
  read every row at about three quarters of its value.
- **Where the gain is.** Not mainly in longer instructions but in idle cycles. A load or a store holds the
  pipeline for two cycles and uses the ALU in at most one of them, so an independent ALU instruction next to it
  can run in the other: `sw ; srli` and `sw ; addi` (3 cycles to 2), `lw ; addi` with a zero offset (3 to
  2, the post-increment load, its two writes landing in different cycles), `add ; sb ; addi` (4 to 2). Pairs
  alone reach 5.4%. Runs of three and four add up to 3.5 points more when they may take two to four cycles:
  `lw ; lw ; addi ; addi` (two loads and two pointer bumps, 6 cycles to 4, 0.86% on its own), `lw ; srli ;
  addi ; xor` (5 to 3), `add ; add ; lbu ; lbu` (6 to 4). Of the 8.97% as-built ceiling, instructions of two,
  three and four cycles carry 3.4, 2.1 and 2.8 points; single-cycle ones 0.6.
- **The encoding wall.** Almost all of it needs more than three register names: under one 32-bit encoding
  the ceiling is 4.1 to 4.8% and longer runs add nothing. The rest is reachable only by decoder fusion over
  three or four instructions, or by a longer encoding.
- **What still fits 32 bits.** The 4.8% that does is today's families plus two the filter excluded: a
  zero-offset load followed by an independent increment (`lw ; addi` 0.71%, with `lh`, `lbu`, `lb` 1.2%
  together; the post-increment load is its commonest case, and its two writes need only one port because
  they fall in different cycles), and a store followed by an increment (`sw ; addi`, `add ; sb ; addi`,
  `sb ; addi ; addi`, 0.5% together). These are the cheapest candidates for a next build.
- **A larger core.** A second write port lifts pairs from 5.4 to 7.7% and long runs to 11%: its top shapes are
  `lw ; addi ; addi` (4 cycles to 2, 1.27%) and `lw ; lui ; addi` (4 to 2). This agrees with F22's estimate
  for the port (about 3 points) from a different model.

**Why it matters.** It answers whether the short implementable list is the filter's fault. Partly: the
one-result, one-cycle rule hides a ceiling four times higher, and the examples above are what a report can
show as "what a larger budget would buy". But the filter is not what keeps them out of a 32-bit ISA
extension; the register fields are. They are fusion candidates, and the measured cost of fusing even two
instructions was 2.9% of area and 0.7 to 1.1 ns on the instruction bus (F27), catching 67 to 85% of pairs (F26).

**Caveats.** An upper bound from a resource model, not a design: it assumes a micro-sequencer that can run
any run atomically (interrupts, faults and debug mid-sequence are ignored), a bypass that lets a zero-offset
access leave the ALU free, internal forwarding registers, and that every run in every block is caught. Nominal
costs (1 for an ALU instruction, 2 for a load or store); multiplies, divides and control transfers are never
part of a run. Embench only; one layout; nothing built or simulated.

**Reproduce.** `.venv/bin/python learned/multicycle_bound.py` (10 s; -> `learned/out/multicycle_bound.tsv`,
`multicycle_shapes.tsv`). Needs the layout-0 profiles (`PROFILE=1 ibex/run-embench.sh base-L0 0`).
