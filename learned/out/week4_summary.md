> Superseded where different by F15 and F31 in `docs/findings.md` (14 implementable keys, 2.83%).

# Week 4: learned space and gates (2026-10-28)

All numbers on the held-out suite (Embench-IoT + CoreMark, 42 builds) unless stated. Regenerate with the
commands in README "Learned space and gates".

## Headroom (F13)

| bits per held-out instruction | static | dynamic |
|---|---|---|
| as encoded (RVC mix) | 22.7 | 24.6 |
| dictionary of whole instructions, no context (joint unigram) | 16.7 | 20.2 |
| transformer, context within block | 13.7 | 14.6 |
| transformer, context within function | 13.1 | 13.9 |

About 42% of fetched bits are redundant given context (static), 43% dynamically. A context-free dictionary
recovers a quarter of the static gap and little of the dynamic one.

## Canonical key (F12) and encoder gate (F14)

The canonical dataflow key (levels 1-3: register names, independent-instruction order, commutative order,
immediate values) maps 62,095 two-instruction patterns onto 10,951 keys and surfaces load-pair/store-pair
style computations no surface form ranked (two loads from one base: best member 41 -> key 6).

Encoder gate, nearest training neighbour of 18,321 held-out surface forms never seen in training:

| run | config | exact key P@1 / P@5 | family P@1 / P@5 | string baseline P@1 (exact / family) |
|---|---|---|---|---|
| v1 | d128, 3 layers, 2 views, T=0.1, 5 epochs | 0.782 / 0.900 | 0.819 / 0.903 | 0.248 / 0.247 |
| v2 | d192, 4 layers, 4 views, T=0.07, 8 epochs | 0.672 / 0.881 | 0.809 / 0.904 | |
| v3 | v1 config, 10 epochs, one-cycle LR | 0.723 / 0.889 | 0.843 / 0.922 | |

Verdict: the exact-level gate (P@1 >= 0.80) FAILS in all three runs; the family-level gate passes in all
three. Two-instruction patterns are the hardest at the exact level (0.52-0.60), longer ones 0.69-0.75.
Reading: the encoder is not a replacement for the canonical key at levels 1-3, where the key is exact and
free; it is reliable for level-4 similarity (same computation, different opcode or width), which is the
only place it can add anything. Clusters are therefore judged at the family level.

## Encoder proposals (clusters of the v1 embedding)

5,999 clusters over the 135,213 patterns carrying 90% of the weight; 732 are novel in the strict sense
(>= 2 canonical keys, one computation family >= 80% of weight). The top proposals: shift-then-add with any
ALU operation as the second step (8 keys), load-then-increment across load widths (5), accumulate chains
across add/or/xor (14 and 26), add-then-load across widths (7), mixed-width load pairs from one base (8),
load-then-branch (14). As found-weight they add 1.3 points static and 3.2 points dynamic over the union of
the discrete rankings.

## Hardware filter and funnel (F15)

Candidates from every ranking (n-gram trim, byte-pair, dataflow-corrected, canonical key, encoder
clusters): 296 patterns -> 13 single_cycle, 5 multi_cycle (load then op), 44 two_results, 234 rejected
(more than two sources, more than one memory access, or immediates that do not fit).

| candidate set | keys | static bytes | app-only static | dynamic bytes | dynamic instructions |
|---|---|---|---|---|---|
| found (all rankings) | 275 | 15.8% | 13.7% | 11.9% | 21.2% |
| found + encoder clusters | 425 | 17.1% | 14.8% | 14.2% | 24.4% |
| two_results (second write port) | 40 | 2.3% | 2.6% | 2.1% | 5.7% |
| implementable + multi_cycle | 14 | 0.35% | 0.6% | 1.1% | 2.3% |
| implementable, single cycle | 11 | 0.28% | 0.6% | 1.1% | 2.3% |

Best single implementable candidates alone (dynamic instruction count): add-then-load 0.62%, shift-add in
place 0.60%, shift-add to a fresh register 0.57%, shift-right-then-add 0.37%, add-then-byte-load 0.25%.
No single candidate reaches 2%; the set of eleven reaches 2.3%. Static savings from single-cycle fusion are
negligible (0.3%).

## Go / no-go (plan, week 4 gate: an implementable candidate saving >= 2% of held-out instructions or bytes)

Read strictly, the gate is not met: no single candidate saves 2%, and static savings are 0.3%. Read as a
set, the eleven single-cycle fusions save 2.3% of held-out dynamic instructions. The funnel's largest step is
found -> implementable (21% -> 2.3% dynamic, 16% -> 0.3% static): the hardware constraints, above all
"one result", discard almost everything the mining found. The two-result class (paired moves, paired
increments, copy-loop bodies), which needs a second register write port or a two-cycle sequence as in
Zcmp, holds 5.7% dynamic and 2.3% static on its own.

Recommendation: a hybrid. (a) Track A on Ibex for the top single-cycle fusions
(shift-add family, indexed load/byte-load), which answers objective 2 (fusion vs extension cost) with the
candidates that actually pass; (b) one two-result instruction prototyped as a two-cycle sequence to put a
measured cost on the "second result" line; (c) Track B (dictionary encoding of sequences) as the static
story, since that is where the headroom is and single-instruction fusion cannot reach it.
