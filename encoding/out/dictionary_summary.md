# Track B, week 5: a dictionary of instruction sequences as a static encoding (F18)

`encoding/dictionary.py`, trained on canonical training code, scored on the 42 held-out builds (greedy
non-overlapping cover of basic blocks, as `learned/funnel.py`). Entries are canonical dataflow keys of 2-4
instruction windows; a codeword names the entry and carries 5 bits per register role, a width class per
immediate slot, and (new in this run) the branch or jump offset of a window that ends in a control transfer.
Codeword budgets: `custom-0` = one major opcode, 25 usable bits; `quadrant` = a whole 32-bit quadrant, 30
usable bits, an upper bound no real encoding space offers. A 16-bit class (one RVC quadrant, 14 usable bits)
was offered in every configuration and never kept: the instructions it evicts cost more than it saves.
Regenerate: `.venv/bin/python encoding/dictionary.py` (about 25 minutes).

| budget | N | entries usable | held-out static bytes | app-only | dynamic bytes | bits/insn static | bits/insn dynamic | instructions covered | in-sample static |
|---|---|---|---|---|---|---|---|---|---|
| custom-0 | 64 | 64 | 1.26% | 1.62% | 1.74% | 22.42 | 24.07 | 2.7% | 1.37% |
| custom-0 | 256 | 256 | 1.99% | 2.28% | 3.05% | 22.25 | 23.77 | 4.4% | 2.13% |
| custom-0 | 1024 | 1024 | **2.33%** | 2.15% | 3.18% | **22.16** | 23.73 | 4.9% | 1.88% |
| custom-0 | 4096 | 1,294 | 1.44% | 0.97% | 0.93% | 22.45 | 24.31 | 3.0% | 1.15% |
| quadrant | 64 | 64 | 2.71% | 2.96% | 4.07% | 22.12 | 23.55 | 5.8% | 3.27% |
| quadrant | 256 | 256 | 5.05% | 4.86% | 6.63% | 21.61 | 22.91 | 11.1% | 4.13% |
| quadrant | 1024 | 1024 | **5.56%** | 5.60% | 7.12% | **21.34** | 22.71 | 12.1% | 4.81% |
| quadrant | 4096 | 4096 | 5.22% | 4.97% | 6.94% | 21.50 | 22.75 | 11.7% | 4.51% |

Against the bounds (bits per held-out instruction, static / dynamic):

| encoding | static | dynamic | fewer static bits than RVC |
|---|---|---|---|
| RVC as encoded | 22.7 | 24.6 | |
| sequence dictionary, custom-0 budget, N = 1024 | 22.2 | 23.7 | 2.6% |
| sequence dictionary, whole quadrant, N = 1024 | 21.3 | 22.7 | 6.2% |
| F16 single-instruction two-class code (16/32, corpus-optimal 16-bit set) | 20.8 | 22.6 | 8.7% |
| F16 three-class code (16/24/32) | 18.9 | 21.1 | 17% |
| F13 context model | 13.1 | 13.9 | 42% |

What the dictionary holds (N = 1024, custom-0): 731 two-, 226 three- and 67 four-instruction entries, 2.2
register roles and 0.9 immediate slots on average, 103 ending in a control transfer. The top entries are
zero-fill store runs (`sw x0 ; sw x0`, `sb x0 x3`), shift-then-add indexing, add-then-load, byte-copy bodies
(`lbu ; addi`), compare chains (`sltiu ; sltiu ; or`) and small-constant triples; the same families Track A
fuses, plus the two-result ones the hardware filter rejected (F15). Held-out saving is at or above the
in-sample figure in every row, so the dictionary transfers; what limits it is the payload: at the custom-0
budget a two-instruction key with three registers and a 12-bit immediate does not fit, and at N = 4096 the
12 index bits leave room for only 1,294 keys.

Lesson recorded: the first run, with the key's dropped branch and jump offsets left unpaid, reported 5.3% and
11.2% for the same two budgets, with `mv ; jal`, `li ; jal` and `li ; beq` at the top. Half of the apparent
value of a sequence dictionary on this corpus is call and branch targets, which a codeword must still carry.

## Decision note (week 7)

Track B stays a measurement. Under the only budget a real design would get, one major opcode, a dictionary
of instruction sequences saves 2.3% of held-out static bytes (0.6 bits per instruction), a quarter of what
re-choosing RVC's 16-bit set alone would save (F16, 1.9 bits) and far from the 9.6 bits of headroom that
F13 locates in context between instructions; even the unrealisable whole-quadrant budget (5.6%, 1.4 bits)
stays below F16's two-class code. A fetch-stage dictionary expander therefore does not earn a Yosys
estimate in week 7. If any static-size hardware is to be costed, it should be the F16 three-class
(16/24/32) code, which is a decoder-format change rather than a table; and the sequence entries that do
carry weight (zero-fill runs, shift-add indexing, add-then-load, byte copy) are the fusion and two-result
candidates already on Track A's list, where their value is dynamic.

**Correction (2026-11-23, project review).** Held-out is not at or above in-sample in every row: it is below in three of the eight (1.26 < 1.37, 1.99 < 2.13, 2.71 < 3.27). The headline size N = 1024 was the best on held-out scores; the in-sample best at one opcode is N = 256 (1.99% of held-out static bytes). See findings F18.
