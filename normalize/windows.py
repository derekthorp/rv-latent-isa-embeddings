"""Stage 4: sliding windows of 2, 3 and 4 consecutive instructions inside basic blocks, with
operands abstracted to roles and both weights attached.

Operates on canonical training function instances and on every held-out instance (held-out programs
are evaluated individually, so they are never deduplicated). A window may contain a control transfer
only in its last position; blocks already end at control transfers and data words, so this holds by
construction.

Per window (lib/prog/opt are the canonical HOST copy; use copy_weights.parquet via fp+func_pos for source attribution):
  fp func_pos        function fingerprint and position of the window's first instruction within the function
  pattern            abstracted text, instructions joined by " ; " (see abstract.py)
  pattern_id         blake2b-64 of the pattern
  k                  window length in instructions
  n_bytes            static weight: bytes the window occupies in this instance
  n_copies           how many identical function instances this canonical one stands for (static multiplier)
  count_self         dynamic weight: this instance's block count (corrected)
  count_all          dynamic weight summed over all copies of the function (training) or = count_self (held-out)
  share_all          per-program normalised dynamic weight summed over all copies (each build contributes one unit)
  lib_share          per-library normalised dynamic weight (each training library contributes one unit)
  static_lib_w       per-library normalised static weight per byte (multiply by n_bytes); every library's distinct code sums to one
  n_ext_src          distinct registers read before being written inside the window (the window's inputs)
  n_written          distinct registers written inside the window
  n_live_out         written registers that may be read after the window (conservative liveness)
  intermediates_dead true when every register written by a non-final instruction is dead after the window,
                     i.e. the window could be replaced by a single instruction with one destination
  n_mem              loads + stores inside the window
  cf_last            last instruction is a branch / jump / system instruction
  has_sp, has_gp     a literal sp / gp operand appears (prologue, stack and global-pointer idioms)

Liveness after the window is decided inside the block only: a register is dead if it is written again
before any read, or if the block ends in a return and the register is caller-saved (t0-t6, a2-a7).
Anything else is treated as live, which under-counts fusable windows rather than over-counting them.
"""
import os, hashlib
import numpy as np, polars as pl
from abstract import Renamer, insn_text, reads_of, write_of, CALLER_SAVED_TEMPS, LOADS, STORES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "normalize", "out")
KS = (2, 3, 4)
CF_SYS = {"ecall", "ebreak", "mret", "sret", "uret", "wfi", "unimp", "dret", "fence", "fence.i", "sfence.vma"}

def block_windows(b):
    """b: dict of column lists for one block, in block_pos order."""
    n = len(b["mnemonic"]); mn = b["mnemonic"]; fmt = b["fmt"]; rd = b["rd"]; rs1 = b["rs1"]; rs2 = b["rs2"]; imm = b["imm"]; ln = b["len"]
    reads = [reads_of(fmt[i], rs1[i], rs2[i]) for i in range(n)]
    writes = [write_of(fmt[i], rd[i]) for i in range(n)]
    is_cf = [fmt[i] in ("B", "J") or mn[i] == "jalr" or mn[i] in CF_SYS for i in range(n)]
    is_ret = (mn[-1] == "jalr" and rd[-1] == 0 and rs1[-1] == 1 and imm[-1] == 0)
    # next_read[i][r]: is register r read at some position > i before being written? (True = live)
    # computed per (position, reg) lazily via forward scan
    def live_after(pos_end, r):
        for j in range(pos_end + 1, n):
            if r in reads[j]: return True
            if writes[j] == r: return False
        return not (is_ret and r in CALLER_SAVED_TEMPS)
    out = []
    for k in KS:
        for s in range(0, n - k + 1):
            e = s + k - 1
            if any(is_cf[i] for i in range(s, e)): continue   # control flow only in last position
            rn = Renamer(); texts = []; ext = set(); written = set(); seen_w = set(); mem = 0
            for i in range(s, e + 1):
                for r in reads[i]:
                    if r not in seen_w: ext.add(r)
                if writes[i] is not None: seen_w.add(writes[i]); written.add(writes[i])
                if mn[i] in LOADS or mn[i] in STORES: mem += 1
                texts.append(insn_text(mn[i], fmt[i], rd[i], rs1[i], rs2[i], imm[i], rn, b["uimm"][i], b["lo_of_upper"][i]))
            live_out = {r for r in written if live_after(e, r)}
            # intermediates: written by a non-final instruction; one rewritten by the final instruction is dead by construction
            inter = {writes[i] for i in range(s, e) if writes[i] is not None} - {writes[e]}
            inter_dead = all(r not in live_out for r in inter)
            pat = " ; ".join(texts)
            out.append((s, k, pat, hashlib.blake2b(pat.encode(), digest_size=8).hexdigest(), int(sum(ln[s:e + 1])), len(ext), len(written), len(live_out), bool(inter_dead), mem, bool(is_cf[e]),
                        any(r == 2 for i in range(s, e + 1) for r in reads[i] + ([writes[i]] if writes[i] else [])),
                        any(r == 3 for i in range(s, e + 1) for r in reads[i] + ([writes[i]] if writes[i] else []))))
    return out

def main():
    ins = pl.read_parquet(os.path.join(OUT, "instructions.parquet"))
    sel = ins.filter(~pl.col("is_data") & (((pl.col("role") == "train") & pl.col("canonical")) | (pl.col("role") == "heldout"))).sort(["lib", "prog", "opt", "block_id", "block_pos"])
    cols = ["mnemonic", "fmt", "rd", "rs1", "rs2", "imm", "uimm", "len", "func_pos", "lo_of_upper", "count_block", "count_all", "share_all", "lib_share", "static_lib_w"]
    rows = []; nblk = 0
    for key, g in sel.group_by(["lib", "prog", "opt", "block_id"], maintain_order=True):
        if g.height < 2: continue
        b = {c: g[c].to_list() for c in cols}
        head = (key[0], key[1], key[2], g["role"][0], key[3], g["func"][0]); ncop = int(g["n_copies"][0]); fp = g["fp"][0]
        for w in block_windows(b):
            s0 = w[0]   # weights are taken at the window's first instruction: copies of this function may be split into
                        # blocks differently (computed jumps), so per-position sums can differ within one block
            rows.append(head + (int(b["count_block"][s0]), int(b["count_all"][s0]), ncop, float(b["share_all"][s0]), float(b["lib_share"][s0]), float(b["static_lib_w"][s0]),
                                fp, int(b["func_pos"][s0]) if b["func_pos"][s0] is not None else None) + w)
        nblk += 1
        if nblk % 100000 == 0: print(f"  {nblk} blocks, {len(rows)} windows", flush=True)
    schema = ["lib", "prog", "opt", "role", "block_id", "func", "count_self", "count_all", "n_copies", "share_all", "lib_share", "static_lib_w", "fp", "func_pos",
              "start_pos", "k", "pattern", "pattern_id", "n_bytes", "n_ext_src", "n_written", "n_live_out", "intermediates_dead", "n_mem", "cf_last", "has_sp", "has_gp"]
    w = pl.DataFrame(rows, schema=schema, orient="row")
    w.write_parquet(os.path.join(OUT, "windows.parquet"), compression="zstd")
    print(f"blocks with >=2 insns: {nblk}, windows: {w.height}")
    tr = w.filter(pl.col("role") == "train")
    for k in KS:
        sub = tr.filter(pl.col("k") == k)
        print(f"\nk={k}: {sub.height} windows, {sub['pattern_id'].n_unique()} distinct patterns. Top by static bytes x copies:")
        top = sub.group_by("pattern").agg((pl.col("n_bytes") * pl.col("n_copies")).sum().alias("static_bytes"), pl.col("count_all").sum().alias("dynamic"), pl.len().alias("occ"), pl.col("intermediates_dead").mean().alias("dead_frac")).sort("static_bytes", descending=True)
        print(top.head(8).to_pandas().to_string(index=False, max_colwidth=70))
        print("  Top by dynamic executions:")
        print(top.sort("dynamic", descending=True).head(8).to_pandas().to_string(index=False, max_colwidth=70))

if __name__ == "__main__":
    main()
