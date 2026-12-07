"""Stage 2: split every function into basic blocks and validate against the dynamic counts.

Leaders (block starts) are:
  - the first instruction of each function and of each section,
  - the target of every direct branch/jump inside the ELF,
  - every `to` address in the edge table (taken branches, indirect jumps, returns, traps, mret),
  - the instruction after any control transfer (branch, jal, jalr, ecall, ebreak, mret, wfi, unimp),
  - the instruction after a data word.
Invariant: every instruction in a block executes exactly as often as the block. Two Spike logging
artifacts break the raw counts and are corrected here:
  - an instruction that traps is not logged as a commit. Under the proxy kernel that is every ecall,
    and every misaligned load/store (pk emulates the access in software and skips the instruction).
    In bare-metal images, the instruction interrupted by a timer tick is likewise not logged.
  - each such skip also produces a spurious edge in the edge table whose `from` is not a control
    transfer. Those edges are ignored as leaders.
The block weight is therefore the MAXIMUM raw count inside the block; instructions get count_block
(the corrected weight) next to count (raw). Blocks that are still non-uniform are listed in
blocks_report.tsv with the raw spread so nothing is hidden.

Writes normalize/out/blocks.parquet and adds block_id / block_pos / count_block to instructions.parquet.
"""
import os, sys
import numpy as np, polars as pl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "normalize", "out")
END_SYS = {"ecall", "ebreak", "mret", "sret", "uret", "wfi", "unimp", "dret"}

def edge_list(lib, opt, prog):
    p = os.path.join(ROOT, "corpus", "counts", lib, opt, f"{prog}.edge.tsv")
    out = []
    try:
        with open(p) as f:
            for line in f:
                a, b, _ = line.rstrip("\n").split("\t"); out.append((int(a, 16), int(b, 16)))
    except FileNotFoundError:
        pass
    return out

def split_one(df: pl.DataFrame):
    df = df.sort("pc")
    pc = df["pc"].to_numpy().astype(np.int64); ln = df["len"].to_numpy().astype(np.int64); mn = df["mnemonic"].to_list()
    fmt = df["fmt"].to_list(); imm = df["imm"].fill_null(0).to_numpy().astype(np.int64); isdata = df["is_data"].to_numpy()
    faddr = df["func_addr"].fill_null(-1).to_numpy(); sect = df["section"].to_list(); cnt = df["count"].to_numpy()
    n = len(pc); pos = {int(a): i for i, a in enumerate(pc)}
    leader = np.zeros(n, dtype=bool); leader[0] = True
    ends = np.zeros(n, dtype=bool)
    for i in range(n):
        if i and (faddr[i] != faddr[i-1] or sect[i] != sect[i-1]): leader[i] = True
        if isdata[i]:
            ends[i] = True
            if i + 1 < n: leader[i+1] = True
            continue
        f = fmt[i]; m = mn[i]
        if f == "B" or f == "J" or m == "jalr" or m in END_SYS:
            ends[i] = True
            if i + 1 < n: leader[i+1] = True
        if f == "B" or f == "J":
            t = int((pc[i] + imm[i]) & 0xffffffff)
            if t in pos: leader[pos[t]] = True
    lib, opt, prog = df["lib"][0], df["opt"][0], df["prog"][0]
    edges = edge_list(lib, opt, prog)
    unmapped_targets = 0; async_from = 0
    for a, t in edges:
        # only a control transfer can create a real leader; a skip over a trapped/emulated instruction
        # or an interrupt return shows up as an edge from a non-transfer and is not a block boundary
        if a in pos and not ends[pos[a]]:
            async_from += 1; continue
        if a in pos and mn[pos[a]] in ("mret", "sret", "uret"):
            continue   # trap return: resumes wherever the interrupt hit, which is not a block boundary of the interrupted code
        if t in pos: leader[pos[t]] = True
        elif a in pos: unmapped_targets += 1
    # lo_of_upper: an I/S-format instruction whose base register was written by lui/auipc earlier in the
    # block with no intervening write; its immediate is the low half of a link-time address
    lo = np.zeros(n, dtype=bool); upper = {}
    rs1a = df["rs1"].fill_null(-1).to_numpy(); rda = df["rd"].fill_null(-1).to_numpy()
    for i in range(n):
        if leader[i]: upper = {}
        if not isdata[i]:
            if fmt[i] in ("I", "S") and rs1a[i] in upper: lo[i] = True
            if fmt[i] == "U" and rda[i] > 0: upper[rda[i]] = True
            elif rda[i] > 0 and fmt[i] in ("R", "I", "J", "CSR", "CSRI"): upper.pop(rda[i], None)
    block_id = np.cumsum(leader) - 1
    bpos = np.zeros(n, dtype=np.int32); cblock = np.zeros(n, dtype=np.uint64)
    starts = np.flatnonzero(leader); stops = np.append(starts[1:], n)
    recs = []
    funcs = df["func"].to_list(); role = df["role"][0]
    for b, (s, e) in enumerate(zip(starts.tolist(), stops.tolist())):
        bpos[s:e] = np.arange(e - s)
        c = cnt[s:e]; cblock[s:e] = c.max()
        recs.append(dict(lib=lib, prog=prog, opt=opt, role=role, block_id=b, func=funcs[s], func_addr=int(faddr[s]) if faddr[s] >= 0 else None,
                         start_pc=int(pc[s]), end_pc=int(pc[e-1]), n_insns=int(e - s), n_bytes=int(ln[s:e].sum()),
                         count=int(c.max()), count_min=int(c.min()), count_max=int(c.max()), uniform=bool(c.min() == c.max()),
                         terminator=mn[e-1] if not isdata[e-1] else "data", has_data=bool(isdata[s:e].any()),
                         falls_through=bool(not (fmt[e-1] == "J" or mn[e-1] in ("jalr",) or mn[e-1] in END_SYS) and not isdata[e-1])))
    blocks = pl.DataFrame(recs)
    ins = df.with_columns(pl.Series("block_id", block_id.astype(np.int32)), pl.Series("block_pos", bpos), pl.Series("count_block", cblock), pl.Series("lo_of_upper", lo))
    return ins, blocks, dict(unmapped_edge_targets=unmapped_targets, async_edges_from_mid_block=async_from)

def main():
    src = pl.read_parquet(os.path.join(OUT, "instructions.parquet"))
    src = src.drop([c for c in src.columns if c.endswith("_right") or c in ("block_id", "block_pos", "count_block", "lo_of_upper")])
    out_ins, out_blk, rep = [], [], []
    for key, df in src.group_by(["lib", "prog", "opt"], maintain_order=True):
        ins, blocks, probs = split_one(df)
        out_ins.append(ins); out_blk.append(blocks)
        nonuni = blocks.filter(~pl.col("uniform") & (pl.col("count_max") > 0))
        rep.append(dict(lib=key[0], prog=key[1], opt=key[2], blocks=blocks.height, executed_blocks=int((blocks["count_max"] > 0).sum()),
                        nonuniform=nonuni.height, nonuniform_insns=int(nonuni["n_insns"].sum()), **probs))
        print(f"{key[0]:16s} {key[1]:16s} {key[2]:3s} blocks={blocks.height:6d} executed={int((blocks['count_max']>0).sum()):6d} nonuniform={nonuni.height:4d} unmapped_targets={probs['unmapped_edge_targets']} async_from={probs['async_edges_from_mid_block']}", flush=True)
    pl.concat(out_ins).write_parquet(os.path.join(OUT, "instructions.parquet"), compression="zstd")
    pl.concat(out_blk).write_parquet(os.path.join(OUT, "blocks.parquet"), compression="zstd")
    pl.DataFrame(rep).write_csv(os.path.join(OUT, "blocks_report.tsv"), separator="\t")

if __name__ == "__main__":
    main()
