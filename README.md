# rv-latent-isa

Latent structure in RISC-V instruction streams: mining rv32imc programs for new instructions and
macro-op fusion candidates, then building the best ones on the Ibex core and measuring them.

The trained window encoder is on Hugging Face: https://huggingface.co/derekthorp/rv-latent-isa-embeddings

Two questions:

1. Does a learned representation of instruction windows (a contrastive encoder) find useful
   candidates that discrete mining (n-grams, byte-pair merging, dataflow mining, an ARISE-style
   generator) misses?
2. For the same candidates, are new instructions or decoder fusion the better route on a small
   in-order core, in cycles and area?

## Results

Held-out programs (Embench-IoT and CoreMark) are never used for discovery; details, caveats and
corrections for every number are in `docs/findings.md`.

- **Found vs buildable.** All candidates together cover 21.1% of held-out executed instructions; the
  14 that fit one Ibex instruction (one cycle, one result) cover 2.83% (F15, F31).
- **Built and measured.** Shift-add (Zba `sh{1,2,3}add`), indexed loads and scaled indexed loads, in
  the Ibex RTL, Spike and an assembly rewriter: 2.2% fewer executed instructions; on Ibex 1.50% of
  Embench cycles as new instructions, 0.94% as decoder fusion, and 2.31% with GCC's own Zba
  code generation plus the rewriter's indexed loads (F26, F30).
- **Cost.** About 0.5% added core area for the new instructions against about 2.9% for fusion (F27).
- **The compiler.** With GCC's instruction scheduling off the best route saves 3.45% of cycles on
  the same hardware (F29).
- **The learned encoder.** It finds more patterns when hardware limits are ignored (25.6% against
  21.1%) but adds no buildable candidate that the held-out programs use, and it does not generalise
  to new forms of known families (0.72 against a 0.80 gate) (F14, F30, F31).
- **Headroom.** A context model needs about 13.2 bits per held-out instruction against 22.7 for RVC
  (F13, F31); realistic encodings recover little of it (a sequence dictionary about 2%, F18).
- **Beyond one cycle.** Allowing multi-cycle fused instructions raises the cycle ceiling from 2.0% to
  9.0% on the same core, but only 4.8% fits a 32-bit encoding (F32).

## Setup

From a clean clone, in this order (macOS with Homebrew, or Linux with apt):

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt    # analysis environment (Python 3.14)
scripts/setup-toolchain.sh   # project GCC 16.1 with an rv32imc multilib (built from source, 30-60 min; the
                             # Homebrew toolchain's libc has no compressed code, F1), Spike, a 32-bit proxy
                             # kernel in toolchain/pk32; smoke-tests them and records corpus/toolchain.txt
corpus/fetch.sh              # shallow-clones every source in corpus/sources.tsv into third_party/
                             # at the commits pinned in corpus/manifest.tsv
scripts/rebuild-corpus.sh    # builds and runs every library (hours)
scripts/rerun-analysis.sh    # normalize -> baselines -> learned -> encoding (about 2 hours)
spike/build.sh               # Spike with the custom extension
ibex/setup.sh && ibex/patch.sh && for x in 0 3 4 7; do XRVLAT=$x ibex/build-sim.sh; done   # Ibex in Verilator
synth/setup.sh               # Yosys, sv2v, OpenSTA, Nangate45; `brew install llvm` for llvm-mca and Clang
```

What is in git: all code, count tables and manifests for every build, result tables and findings.
What is not: `toolchain/`, `third_party/`, ELFs, and the large derived tables (`normalize/out/*.parquet`,
`baselines/out/*.tsv`), which the normalize and baselines stages regenerate (`scripts/rerun-analysis.sh`).

Fixed target for the whole corpus: `-march=rv32imc -mabi=ilp32`, built at both
`-Os` and `-O2`. Tool versions are recorded in `corpus/toolchain.txt`.

## Corpus

Each library has a driver `corpus/lib/<lib>.sh` that builds self-checking
programs (main returns 0 only on correct results), runs each on Spike, and
records one row per (program, opt) in `corpus/builds/<lib>.tsv`. Harness
sources, configs and patches live in `corpus/lib/<lib>/`. Nothing under
`third_party/` is modified.

```sh
corpus/lib/zlib.sh                      # build + run both opt levels; skips rows that already passed
OPTS=Os SPIKE_TIMEOUT=120 corpus/lib/zlib.sh   # quick iteration
FORCE=1 corpus/lib/zlib.sh              # rebuild everything for the library
corpus/refresh-counts.sh zlib           # recompute manifest totals from the count tables
```

The shared convention is `corpus/common.sh` (`build_one`). It fixes the flags,
compiles, runs the ELF on Spike under the 32-bit proxy kernel (or bare-metal
with `BARE=1`), and reduces Spike's commit log on the fly with
`corpus/counts.awk` into two small tables per run:

- `corpus/counts/<lib>/<opt>/<prog>.pc.tsv`: `pc  length  count`, one row per
  executed instruction address. Every instruction in a basic block executes as
  often as the block, so this gives the exact dynamic weight of any
  within-block window.
- `corpus/counts/<lib>/<opt>/<prog>.edge.tsv`: `from  to  count` for every
  non-fall-through transition (taken branches, jumps, returns), which recovers
  block-to-block frequencies and the real targets of indirect jumps.

Full traces are not kept (a million-iteration loop is one row), but every run
is deterministic and `FULL_TRACE=1` regenerates one on demand. ELFs land in
`corpus/build/<lib>/<opt>/` (gitignored, rebuilt from the manifests); the
count tables and manifests are committed.

| lib | role | programs | notes |
|---|---|---|---|
| tacle-bench | train | 57 | kernel, sequential, app, test groups; parallel/ skipped |
| freertos-kernel | train | 7 | bare-metal image, HTIF exit, M-mode counts |
| zlib | train | 8 | upstream example/infcover plus harnesses |
| picolibc | train | 12 | linked against picolibc, not newlib, via a pk syscall layer |
| mibench | train | 22 | small inputs, argv via `RUN_ARGS`, reference-output checks |
| littlefs | train | 12 | RAM block device; power-loss, bad-block, multiversion cases |
| lua | train | 14 | 12 trimmed `testes/` scripts embedded as C strings, 2 synthetic |
| mbedtls | train | 16 | 7 upstream self-tests, 9 known-answer programs |
| sqlite | train | 10 | amalgamation 3.54.1, `:memory:` databases, FTS5 and R-tree |
| zephyr | train | 10 | qemu_riscv32 board runs unchanged on Spike; Zephyr SDK gcc 14.3 |
| embench-iot | held out | 19 | all programs in this tree (v2 dropped cubic, minver, nbody, st); never used in pattern discovery |
| coremark | held out | 2 | performance-run and validation-run seeds, fixed 20 iterations; Ibex bring-up check |

## Normalize

`normalize/` turns the ELFs and count tables into Parquet tables under `normalize/out/`
(gitignored; rebuilt in about five minutes):

```sh
.venv/bin/python normalize/extract.py    # decode every executable section, join counts  -> instructions.parquet
.venv/bin/python normalize/blocks.py     # basic blocks, trap-skip correction            -> blocks.parquet (+block_id, count_block)
.venv/bin/python normalize/dedup.py      # function fingerprints, canonical copies, origin -> functions.parquet (+fp, canonical, count_all)
.venv/bin/python normalize/windows.py    # abstracted 2/3/4-instruction windows, weights -> windows.parquet
.venv/bin/python normalize/report.py     # entropy vs width, mnemonic tables, origin split -> normalize/out/report/
.venv/bin/python normalize/verify_decoder.py <elf...>   # cross-check decode.py against objdump -M no-aliases
```

- `decode.py` is a field-exact RV32IMC/Zicsr decoder; every compressed instruction is expanded to
  its base form (the original length and mnemonic are kept), verified against objdump on every
  instruction in the corpus.
- Blocks start at function entries, direct targets, control-transfer targets seen in the edge
  tables, and after any control transfer. Spike does not log an instruction that traps (ecall,
  pk-emulated misaligned access, interrupted instruction), so the block weight is the maximum raw
  count inside the block; `count` keeps the raw value.
- Functions are fingerprinted on their instruction sequence with link-time material removed and
  deduplicated within the training set; the canonical copy carries `n_copies` and `count_all`.
  Each function is tagged `origin` = app / libc / libm / libgcc / picolibc.
- `abstract.py` renames registers by first appearance (x0, ra, sp, gp, tp literal), keeps shift
  amounts and small immediates literal, buckets others by signed bit width, drops pc-relative
  offsets, and spells both forms of a register move as `mv`.
- `exclude.tsv` lists builds kept in the corpus but excluded from training statistics, with reasons.

## Baselines

`baselines/ngram.py` ranks the 2/3/4-instruction window patterns under several weightings and writes
`baselines/out/ngram_k{2,3,4}.tsv` (gitignored, one minute to regenerate) and `ngram_summary.txt`:

| weight | meaning |
|---|---|
| `dyn_raw` | executions summed over every copy of the code |
| `dyn_prog` | each build normalised to one unit (long runs cannot dominate; many-program suites can) |
| `dyn_lib` | each training library normalised to one unit (the corpus was chosen for breadth of idiom) |
| `dyn_trim` | `dyn_lib` minus the pattern's single largest library (one small library cannot carry a pattern) |
| `static_raw` / `static_lib` / `static_trim` | bytes x copies, and the per-library analogues over distinct code |

`baselines/bpe.py` merges adjacent units by weighted joint-abstraction frequency (macros up to 4
instructions), `baselines/dfg.py` mines non-adjacent dependent pairs with private, dead intermediates and
reports what n-grams miss, and `baselines/arise.py` reimplements ARISE's greedy generator and selector
(strict and permissive variants, in-sample and held-out). `baselines/canon.py` assigns every pattern a
canonical dataflow-graph key (register names, independent-instruction order, commutative operand order and
immediate values normalised) and ranks by key; `canon_keys.parquet` joins to windows on pattern_id.
Results: `baselines/out/week3_summary.md`, `baselines/out/canon_summary.txt`.

Every pattern also carries where its weight comes from (`n_libs`, `top_lib`, `top_lib_frac`), a
`small_lib_dominated` flag (over half the weight from a library that is under 5% of raw executions) and a
`robust` flag (present in at least 7 libraries, no library above 60%). Weights are attributed to the library
whose programs executed or contain the code (`normalize/out/copy_weights.parquet`), not to the library
that happens to host the canonical copy. Held-out (Embench-IoT, CoreMark) weights are attached per pattern
for later scoring and never affect the ranking.

## Learned space and gates

`learned/` holds the learned stages; outputs go to `learned/out/` (large files gitignored).

```sh
.venv/bin/python learned/headroom.py --context function|block --epochs 6   # held-out bits/instruction under a context model
.venv/bin/python learned/headroom_baselines.py                            # joint-unigram (dictionary, no context) reference
.venv/bin/python learned/encoder.py --epochs 10                            # contrastive encoder; gate = nearest-neighbour key agreement
.venv/bin/python learned/cluster.py --cover 0.9                            # clusters -> candidate groupings (novel = several keys, one family)
.venv/bin/python learned/hw_filter.py                                      # Ibex one-instruction constraints over every ranking's candidates
.venv/bin/python learned/funnel.py                                         # headroom -> found -> implementable on the held-out suite
.venv/bin/python learned/code_lengths.py                                   # optimal code lengths: one/two/three/unlimited length classes vs RVC (F16)
```

- `headroom.py`: field-level autoregressive transformer (mnemonic, registers, immediate class), real ABI
  registers, immediate values costed per class; bound on bits per instruction of the actual binaries.
- `encoder.py`: supervised-contrastive encoder over window patterns; positives share a canonical key
  (strong) or a family key (weak); validated on held-out surface forms never seen in training.
- `cluster.py`: spherical k-means over the top-weight patterns; a cluster is a proposal when it spans
  several canonical keys within one computation family (an instruction with an opcode or width field).
- `hw_filter.py`: at most two register sources, one live result, at most one memory access, control flow
  last, immediates that fit the format, one-cycle datapath; categories single_cycle / multi_cycle /
  two_results / rejected.
- `funnel.py`: greedy non-overlapping matching of candidate keys on each held-out build; static bytes,
  dynamic bytes and dynamic instruction count saved, mean over the 42 builds, also on unshared code.
- `code_lengths.py`: the Huffman / length-class bound on encoding single instructions: a corpus-optimal
  16-bit dictionary (two classes), a 16/24/32 code, and an unrestricted prefix code, trained on training
  code and scored held-out against RVC's measured 22.7 / 24.6 bits.
- `ibex/`: the Ibex simple system in Verilator (bring-up, CoreMark baseline) for the cycle measurements.

## Rewriter, golden model and dictionary encoding

Encodings are in `docs/isa_ext.md` (A1 shift-add = Zba `sh{1,2,3}add`; A2 add-then-load = custom-0
`lw.idx` / `lbu.idx`, extension name `xrvlat`). The candidates and why they were chosen: F15 and F17 in
`docs/findings.md`, and `learned/out/week4_summary.md`.

```sh
spike/build.sh                        # patched Spike (spike/patches/) -> toolchain/spike-ext; REGEN=1 rewrites the patch
spike/test/run.sh                     # .insn unit test: passes on spike-ext, illegal instruction on the unpatched Spike
.venv/bin/python rewrite/test_peephole.py          # the peephole on hand-written assembly (every form and near miss)
rewrite/build.sh baseline             # held-out suite through the unchanged drivers -> rewrite/out/baseline (must reproduce corpus/)
rewrite/build.sh null                 # compiler wrapper with no patterns: -S / -c path must be byte-identical
rewrite/build.sh a1a2                 # rewritten (a1, a2 or both), run on spike-ext with --isa=rv32imac_zba_xrvlat
rewrite/build.sh zba-gcc              # compiler route: -march=rv32imc_zba, how many sh{k}add GCC emits itself
.venv/bin/python rewrite/compare.py a1a2           # stdout identical? instructions and bytes saved, sites per form -> rewrite/out/compare_*.tsv
.venv/bin/python encoding/dictionary.py            # Track B: sequence dictionary, N x codeword budget sweep -> encoding/out/dictionary.tsv
```

- `rewrite/peephole.py` rewrites the frozen patterns in GCC's `-S` output (labels and non-trivial directives
  end a block; `.loc` / `.cfi_*` between the pair are kept; D = X makes the intermediate dead by construction)
  and tags every site with its abstracted form so counts compare with `learned/out/candidates.tsv` key by key.
  `rewrite/cc-rewrite.sh` stands in for the compiler in the corpus drivers (`CC=`), so flags, newlib and the
  link line are the manifests' own; outputs go under `OUT_ROOT` so the corpus is never overwritten.
- Results: `rewrite/out/week5_summary.md` (F17): all 42 rewritten held-out builds pass their self-checks with identical output,
  1.68% of dynamic instructions and 0.32% of application bytes saved from 1,096 sites, equal to the pattern-level prediction (made with the rewriter's own matching rules) on every build;
  the Linux baseline reproduces the committed count tables 42/42.
- `encoding/dictionary.py`: canonical keys of 2-4-instruction windows as dictionary entries with a 5-bit
  register payload per role and a width class per immediate slot; 16-bit codeword when the index plus payload
  fits one RVC quadrant, 32-bit when it fits one major opcode (or a whole quadrant, the upper bound); trained on
  canonical training code, scored by greedy non-overlapping cover on held-out, reported in bits per instruction
  against RVC (22.7), F16 (20.8) and F13 (13.1). Result (F18, `encoding/out/dictionary_summary.md`): about 2% of
  held-out static bytes under a one-opcode budget, 5.6% with a whole quadrant, a 16-bit class never worth its RVC
  quadrant; Track B stays a measurement.

## Ibex RTL, unit tests and Embench harness

Details and commands in `ibex/README.md`.

- **RTL.** `ibex/patches/0001-xrvlat.patch` on a worktree of the pinned Ibex (`ibex/patch.sh`), one parameter
  `Xrvlat`: Zba shift-add alone (1), custom-0 `lw.idx` / `lbu.idx` (2), decoder fusion of the same two families
  in the IF stage with a fetch-FIFO lookahead and double pop (4). Everything off is the unmodified core, cycle for
  cycle.
- **Unit tests against Spike** (`ibex/test/`): random programs with every pattern variant, near misses, branch
  targets, interrupts and must-trap cases, compared commit by commit with the patched Spike; 320/320 over 40 seeds.
- **Embench-IoT on Ibex** (`ibex/sw/embench/`, `build-embench.sh`, `run-embench.sh`): bare-metal harness timing
  `benchmark()` with the core's counters, corpus flags unchanged; all 228 runs verify. First numbers (F19): new
  instructions 1.1% of cycles, fusion 0.9% (83% of sites, one cycle per pair), against 1.7% of instructions (the explanation
  first given for the gap is corrected in F19 and F26).
- **Follow-ups** (F20-F22): GCC's Zba plus the rewriter's indexed loads is the best route, 2.0% of Embench
  cycles; Ibex's own Zcmp (stack save/restore) removes 1.0% of retirements and no cycles net of fetch noise; a
  trace-based bound puts a second register write port at about 3% of cycles, the cheaper half of it an issue rule rather than a register-file change.
  `learned/candidate_scan.py` and `learned/two_port_bound.py` score further candidates on the held-out counts.
- **Scaled indexed loads** (A4, F23): `l{b,h,w,bu,hu}.idx rd,rs1,rs2,k`, address `(rs1 << k) + rs2`, on Spike,
  Ibex, the rewriter and the tests; GCC's Zba plus the rewriter's indexed loads now saves 2.3% of Embench cycles.

## Measurement

Findings F25-F32 in `docs/findings.md`. Additional tools: Yosys, sv2v, OpenSTA and the Nangate45 library
(`synth/setup.sh`), LLVM for llvm-mca and Clang (`brew install llvm`).

```sh
.venv/bin/python learned/candidate_scan.py --set train     # candidate list ranked on training code only (F25)
ibex/run-sites.sh                                          # per-site cycle accounting on Ibex, five code layouts (F26)
python3 ibex/site_summary.py                               #   -> ibex/results/embench/site_summary.tsv
synth/all.sh && .venv/bin/python synth/summary.py          # area and timing, 14 configurations x 4 ABC targets (F27)
IBEX_WB=1 XRVLAT=3 ibex/build-sim.sh                       # 3-stage Ibex for the cross-core comparison
.venv/bin/python costmodel/model.py && .venv/bin/python costmodel/rank.py    # candidates x five cores, rank changes (F28)
rewrite/compiler_experiment.sh                             # GCC levels and single passes off, Spike (F29)
XFLAGS="-fno-schedule-insns -fno-schedule-insns2" XTAG=nosched SEEDS=0 ibex/run-sites.sh   # the same in Ibex cycles
rewrite/build.sh clang && .venv/bin/python learned/candidate_scan.py --root rewrite/out/clang   # second compiler
.venv/bin/python rewrite/arise_metrics.py                  # ARISE's three metrics for every built variant (F30)
```

- **Per site** (F26): away from branch targets a new instruction saves exactly one cycle per instruction removed,
  and fusion exactly one per fused pair; the rest of a two-binary difference is code layout, which alone moves a
  program by 2.2%. Layout-averaged over 38 Embench builds and five layouts: rewriter 1.50% of cycles, fusion 0.94%,
  GCC Zba plus the rewriter's indexed loads 2.31%.
- **Cost** (F27): the new instructions add about 0.5% to the core's area, fusion about 2.9%; fusion adds 0.7 to
  1.1 ns from the instruction bus to the first register. The Yosys flow does not resolve either route's effect
  on the core's maximum frequency.
- **Other cores** (F28): the three built families are the top three on all five cores scored (2- and 3-stage
  Ibex measured; 5-stage and two out-of-order cores as llvm-mca models); only the tail reorders.
- **The compiler** (F29): with GCC's instruction scheduling off the best route saves 3.45% of Embench cycles on
  unchanged hardware instead of 2.31%; the flag alone is worth 0.75%, almost all of it at -O2 and in a few
  programs. The three families persist under Clang.
- **Retraining** (F31, 2026-11-24): the two training programs that duplicate held-out ones are excluded and the
  whole analysis rerun (`scripts/rerun-analysis.sh`); no result changes (implementable set 2.83%).
- **Multi-cycle ceiling** (F32, `learned/multicycle_bound.py`): if fused instructions may take several cycles,
  the datapath ceiling rises from 2.0% to 9.0% of Embench cycles on Ibex as built (12.0% with a second write port
  and a separate address adder), but only 4.8-5.8% fits a 32-bit encoding. A ceiling, not a design.
- **Review** (2026-11-23): independent reviews of every stage; corrections are marked in place in the findings
  (F3-F30), including an RTL fix for scaled indexed loads that cross a word boundary, a corrected hardware filter
  (14 implementable candidates), and the withdrawal of two earlier claims.

## Findings

`docs/findings.md` is the log of results: one entry per finding with claim, evidence, caveats, corrections and how to reproduce it.

## Layout

- `corpus/`      sources list, fetch script, build convention, drivers, manifests, count tables
- `normalize/`   decode, basic-block split, dedup, operand abstraction, windows, report
- `baselines/`   n-gram ranking, byte-pair merging, dataflow-graph mining, ARISE-style generator; see `baselines/out/week3_summary.md`
- `learned/`     headroom model, contrastive encoder, clustering, hardware filter, funnel, multi-cycle bound
- `rewrite/`     assembly-level rewriter emitting Zba and custom-0 instructions; variant builds and comparison
- `spike/`       custom-extension patch (golden model), build script, unit test
- `encoding/`    sequence-dictionary encoding analysis
- `ibex/`        Ibex simple system, CoreMark baseline, decoder/datapath patch and fusion detector, Embench harness
- `synth/`       Yosys + OpenSTA flow on lowRISC's constraints; matrix, summary, results
- `costmodel/`   cross-core ranking: Ibex profiles and llvm-mca models

## Acknowledgements

Much of the code, analysis and documentation in this repository was written with the help of Claude
(Anthropic), an AI assistant, working under my direction; I chose the questions, reviewed the results and
made the decisions.

## License

MIT for this project's own code and data (`LICENSE`). Third-party material (the Ibex and Spike patches, the
CoreMark port, generated Mbed TLS headers) keeps its own license; see `THIRD_PARTY_NOTICES.md`.
