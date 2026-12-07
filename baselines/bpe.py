"""Week-3 baseline 2: byte-pair merging over basic blocks.

Each canonical training block is a sequence of instructions. Repeatedly, the adjacent pair of units with
the largest total weight is merged into one unit, where a pair's identity is the JOINT operand abstraction
of all its instructions (abstract.insn_text with one Renamer across the unit), so "slli then add
consuming it" and "slli then unrelated add" are different pairs. Merged units can merge again, so
macros of 3 and 4 instructions emerge from the data. Constraints: a unit holds at most MAX_SIZE
instructions and a control transfer may only be its last instruction.

Weight of an occurrence is the block's weight under the chosen scheme (dyn_lib, dyn_raw, static_lib,
static_raw; static uses the unit's byte size times the per-byte weight). Counts are maintained
incrementally (standard BPE): only the neighbourhoods of merged occurrences are updated.

For each merge we record rank, pattern, size, weight at merge time, and the source-library concentration
(via copy_weights.parquet), so a merge driven by one small library is visible.

Usage: bpe.py [--weight dyn_lib|dyn_raw|static_lib|static_raw] [--merges N]
Outputs: baselines/out/bpe_<weight>.tsv and a summary print.
"""
import os, sys, argparse
from collections import defaultdict
import polars as pl
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "normalize"))
from abstract import Renamer, insn_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); OUT = os.path.join(ROOT, "baselines", "out"); os.makedirs(OUT, exist_ok=True)
MAX_SIZE = 4
CF_SYS = {"ecall", "ebreak", "mret", "sret", "uret", "wfi", "unimp", "dret", "fence", "fence.i", "sfence.vma"}

def is_cf(mn, fmt, rd, rs1):
    return fmt in ("B", "J") or mn == "jalr" or mn in CF_SYS

class Block:
    __slots__ = ("ins", "units", "w", "fp", "fpos")
    def __init__(self, ins, w, fp, fpos):
        self.ins = ins                      # list of (mn, fmt, rd, rs1, rs2, imm, uimm, len, cf, lo)
        self.units = [[i] for i in range(len(ins))]
        self.w = w                          # per-instruction weight (taken at a unit's first instruction)
        self.fp = fp; self.fpos = fpos

def pattern_of(block, idxs):
    rn = Renamer()
    return " ; ".join(insn_text(*block.ins[i][:6], rn, block.ins[i][6], block.ins[i][9]) for i in idxs)

def unit_bytes(block, idxs): return sum(block.ins[i][7] for i in idxs)

def can_merge(block, a, b):
    if len(a) + len(b) > MAX_SIZE: return False
    # control flow only at the very end of the merged unit
    return not any(block.ins[i][8] for i in a) and not any(block.ins[i][8] for i in b[:-1])

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--weight", default="dyn_lib"); ap.add_argument("--merges", type=int, default=150); args = ap.parse_args()
    static = args.weight.startswith("static")
    ins = pl.read_parquet(os.path.join(NOUT, "instructions.parquet")).filter(~pl.col("is_data") & (pl.col("role") == "train") & pl.col("canonical")) \
            .sort(["lib", "prog", "opt", "block_id", "block_pos"])
    wcol = {"dyn_lib": "lib_share", "dyn_raw": "count_all", "dyn_prog": "share_all", "static_lib": "static_lib_w", "static_raw": "n_copies"}[args.weight]
    blocks = []
    for key, g in ins.group_by(["lib", "prog", "opt", "block_id"], maintain_order=True):
        if g.height < 2: continue
        rows = list(zip(g["mnemonic"], g["fmt"], g["rd"], g["rs1"], g["rs2"], g["imm"], g["uimm"], g["len"]))
        rows = [r + (is_cf(r[0], r[1], r[2], r[3]), lo) for r, lo in zip(rows, g["lo_of_upper"])]
        blocks.append(Block(rows, [float(x) for x in g[wcol]], g["fp"][0], int(g["func_pos"][0]) if g["func_pos"][0] is not None else -1))
    print(f"{len(blocks)} blocks, weight={args.weight}", flush=True)
    # ---- initial pair index: pattern -> {(block_idx, unit_idx)}; weight accumulators
    occ = defaultdict(set); wsum = defaultdict(float); pat_cache = {}
    def pair_key(bi, ui):
        b = blocks[bi]; a, c = b.units[ui], b.units[ui + 1]
        if not can_merge(b, a, c): return None
        return pattern_of(b, a + c)
    def occ_weight(bi, ui):
        b = blocks[bi]; first = b.units[ui][0]
        return b.w[first] if not static else b.w[first] * unit_bytes(b, b.units[ui] + b.units[ui + 1])
    def add_pair(bi, ui):
        k = pair_key(bi, ui)
        if k is None: return
        occ[k].add((bi, ui)); wsum[k] += occ_weight(bi, ui)
    def remove_pair(bi, ui):
        k = pair_key(bi, ui)
        if k is None or (bi, ui) not in occ[k]: return
        occ[k].discard((bi, ui)); wsum[k] -= occ_weight(bi, ui)
    for bi, b in enumerate(blocks):
        for ui in range(len(b.units) - 1): add_pair(bi, ui)
    print(f"{len(occ)} distinct adjacent pairs", flush=True)
    # ---- merge loop
    merges = []
    cw = pl.read_parquet(os.path.join(NOUT, "copy_weights.parquet"))
    def drop_block_pairs(bi):
        b = blocks[bi]
        for ui in range(len(b.units) - 1):
            k = pair_key(bi, ui)
            if k is not None and (bi, ui) in occ[k]:
                occ[k].discard((bi, ui)); wsum[k] -= occ_weight(bi, ui)
    def add_block_pairs(bi):
        for ui in range(len(blocks[bi].units) - 1): add_pair(bi, ui)
    for rank in range(1, args.merges + 1):
        live = [(k, v) for k, v in wsum.items() if occ.get(k)]
        if not live: break
        pat, wt = max(live, key=lambda kv: kv[1])
        if wt <= 0: break
        by_block = defaultdict(list)
        for bi, ui in occ[pat]: by_block[bi].append(ui)
        merged = 0; src = []; merged_w = 0.0
        for bi in by_block:
            b = blocks[bi]
            drop_block_pairs(bi)                       # take every pair of this block out of the index
            ui = 0
            while ui < len(b.units) - 1:               # merge non-overlapping occurrences left to right
                if pair_key(bi, ui) == pat:
                    merged_w += occ_weight(bi, ui)
                    b.units[ui] = b.units[ui] + b.units[ui + 1]; del b.units[ui + 1]
                    merged += 1; src.append((b.fp, b.fpos + b.units[ui][0] if b.fpos >= 0 else None))
                ui += 1
            add_block_pairs(bi)                        # and put the new neighbourhood back
        if merged == 0:
            occ.pop(pat, None); wsum.pop(pat, None); continue
        for k in [k for k in list(occ) if not occ[k]]: occ.pop(k, None); wsum.pop(k, None)
        size = pat.count(" ; ") + 1
        # concentration via copy weights of the merged occurrences' first instruction
        conc = ""
        if src:
            s = pl.DataFrame({"fp": [a for a, _ in src], "func_pos": [p for _, p in src]}).drop_nulls()
            if s.height:
                d = s.join(cw, on=["fp", "func_pos"], how="inner").group_by("src_lib").agg(pl.col("lib_share" if not static else "static_lib_w").sum().alias("w"))
                tot = d["w"].sum()
                if tot > 0:
                    d = d.sort("w", descending=True); conc = f"{d['src_lib'][0]}:{d['w'][0]/tot:.2f} n_libs={d.height}"
        # `weight` is the merge criterion (all adjacent occurrences, overlapping ones included, as in standard BPE);
        # `merged_weight` is the weight of the non-overlapping occurrences actually merged (runs like mv;mv;mv differ)
        merges.append(dict(rank=rank, pattern=pat, size=size, weight=wt, merged_weight=merged_w, occurrences=merged, concentration=conc))
        print(f"{rank:4d} {wt:.6g} ({merged_w:.6g}) x{merged:<6d} size={size} {conc:28s} {pat}", flush=True)
    pl.DataFrame(merges).write_csv(os.path.join(OUT, f"bpe_{args.weight}.tsv"), separator="\t")

if __name__ == "__main__":
    main()
