"""Track B, week 5: a dictionary of instruction SEQUENCES as a static code-size encoding (finding F18).

Entries are canonical dataflow keys of 2-4-instruction windows (baselines/canon.py: register names,
independent-instruction order, commutative operand order and immediate values normalised). A use of an
entry is one codeword that names the entry and carries the payload the key abstracted away:

    payload bits = 5 x (distinct non-literal register roles) + (immediate slots) x w

with w a width class chosen per entry in training (an instance fits if every immediate fits in w bits;
widths are the abstraction's tokens: shift amounts and small literals exact, b<n> buckets n bits, stack /
global / lui-low offsets 12 bits). A codeword is 16 bits when log2(N) + payload <= --bits16 (default 14:
one RVC quadrant, bits[1:0] as the length marker), 32 bits when <= --bits32 (25: one major opcode such as
custom-0, which is free; 30: a whole 32-bit quadrant, the upper bound), and the entry is unusable
otherwise. Replacing a window of b bytes saves b - 2 or b - 4 bytes. The 16-bit class is not free: RVC
already fills all three 16-bit quadrants, so taking one over costs 2 bytes for every instruction currently
encoded in it; that loss (the cheapest quadrant, from the `raw` encodings of the held-out instructions) is
charged against the 16-bit rows, so they are comparable with F16, which refilled the whole 16-bit space.
With --bits16 0 the dictionary is 32-bit only. This is the sequence analogue of the F16 two-class code
(single instructions with real registers) and is scored the same way: bits per held-out instruction,
pooled over the suite as F16 and F13 are, against RVC as encoded; the % rows are per-build means as in
learned/funnel.py.

Training (static, on canonical training code, distinct bodies): for each key the best (w) by unconstrained
saving; the top N keys are then refined by a greedy non-overlapping cover of the training blocks (--rounds):
entries that realise little are swapped for the next candidates, because overlapping windows mean the
unconstrained savings do not add. Scoring (held-out, every build): greedy longest-first non-overlapping
cover per basic block as in learned/funnel.py; static bytes (all code and app-only, F10), dynamic bytes,
bits per instruction static and dynamic; in-sample on training too. Held-out code never enters training.

usage: .venv/bin/python encoding/dictionary.py [--ns 64,256,1024,4096] [--bits16 14] [--bits32 25] [--rounds 2]
   -> encoding/out/dictionary.tsv, dictionary_entries_N<n>.tsv, summary print
"""
import os, sys, math, argparse, re
from collections import defaultdict, Counter
import polars as pl
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "baselines"))
from canon import parse, imm_width, LITERAL
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "normalize"))
from abstract import signed_bits

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); BOUT = os.path.join(ROOT, "baselines", "out"); OUT = os.path.join(ROOT, "encoding", "out")
os.makedirs(OUT, exist_ok=True)

CF_OFFSET = re.compile(r"\b(jal >|beq |bne |blt |bge |bltu |bgeu )")

def key_shape(key):
    """roles and immediate slots of a canonical key: (n_roles, n_imm). The abstraction drops branch and jump
    offsets (they are link-time addresses), but a codeword must still carry the target, so a window ending in a
    branch or jal gets one more payload slot; its width per instance comes from the instruction's own offset."""
    roles = set(re.findall(r"\br\d+\b", key)); n_imm = key.count("#") + (1 if CF_OFFSET.search(key) else 0)
    return len(roles), n_imm

def pattern_width(pattern):
    """Max immediate width (bits) over the window's instructions, from the abstracted tokens."""
    w = 0
    for t in pattern.split(" ; "):
        i = parse(t)
        if i is None: return None
        w = max(w, imm_width(i.imm))
    return w

def codebytes(n_entries, n_roles, n_imm, w, bits16, bits32):
    p = math.ceil(math.log2(max(n_entries, 2))) + 5 * n_roles + n_imm * w
    if p <= bits16: return 2
    if p <= bits32: return 4
    return None

class Cover:
    """Greedy longest-first non-overlapping cover of blocks by dictionary entries."""
    def __init__(self, entries, bits16, bits32, n_entries):
        self.e = entries; self.b16, self.b32, self.n = bits16, bits32, n_entries
        self.cb = {k: codebytes(n_entries, *key_shape(k), w, bits16, bits32) for k, w in entries.items()}

    def run(self, blocks):
        """blocks: iterable of (n_insns, {(start, k): (key, width, n_bytes)}, counts list, app flag).
        Returns dict of static, static_app, dyn_bytes saved, codeword uses n16 / n32, instructions covered."""
        g = dict(static=0.0, static_app=0.0, dyn_bytes=0.0, n16=0, n32=0, insns_covered=0)
        for n, win, counts, app in blocks:
            i = 0
            while i < n:
                hit = None
                for k in (4, 3, 2):
                    x = win.get((i, k))
                    if x is None: continue
                    key, width, nb = x
                    w = self.e.get(key)
                    if w is None or width > w: continue
                    cb = self.cb[key]
                    if cb is None or cb >= nb: continue
                    hit = (k, nb - cb, cb); break
                if hit:
                    k, saved, cb = hit; c = counts[i]
                    g["static"] += saved; g["dyn_bytes"] += saved * c; g["insns_covered"] += k
                    if app: g["static_app"] += saved
                    g["n16" if cb == 2 else "n32"] += 1
                    i += k
                else: i += 1
        return g

def load(ks):
    w = pl.read_parquet(os.path.join(NOUT, "windows.parquet")).filter(pl.col("k").is_in(ks))
    keys = pl.read_parquet(os.path.join(BOUT, "canon_keys.parquet")).drop_nulls("dfg_key").select("pattern_id", "dfg_key", "pattern")
    pw = {pid: pattern_width(p) for pid, p in zip(keys["pattern_id"], keys["pattern"])}
    keys = keys.with_columns(pl.col("pattern_id").map_elements(lambda p: pw.get(p), return_dtype=pl.Int64).alias("width")).drop_nulls("width")
    w = w.join(keys.select("pattern_id", "dfg_key", "width"), on="pattern_id", how="inner")
    ins = pl.read_parquet(os.path.join(NOUT, "instructions.parquet")).filter(~pl.col("is_data"))
    # branch / jal offset of a window's last instruction: payload bits = signed bits of the offset minus the implicit
    # zero bit (code_lengths.payload_width); the window's width class is the max over its immediates and this
    cf = ins.filter(pl.col("fmt").is_in(["B", "J"])).select("lib", "prog", "opt", "block_id", pl.col("block_pos").alias("_pos"),
                                                              pl.col("imm").map_elements(lambda v: max(signed_bits(int(v)) - 1, 0), return_dtype=pl.Int64).alias("cf_width"))
    w = w.with_columns((pl.col("start_pos") + pl.col("k") - 1).alias("_pos")).join(cf, on=["lib", "prog", "opt", "block_id", "_pos"], how="left")
    n_cf = int(w["cf_last"].sum()); n_hit = int((w["cf_last"] & w["cf_width"].is_not_null()).sum())
    print(f"windows ending in a control transfer: {n_cf}; with a branch/jal offset joined: {n_hit} (the rest end in jalr/system, whose '#' is already in the key)", flush=True)
    w = w.with_columns(pl.max_horizontal(pl.col("width"), pl.col("cf_width").fill_null(0)).alias("width")).drop("_pos", "cf_width")
    train_fps = set(ins.filter(pl.col("role") == "train")["fp"].drop_nulls().unique().to_list())
    return w, ins, train_fps

def blocks_of(w, ins, train_fps, role):
    """Per build: list of blocks as Cover.run wants them, plus totals."""
    sel = ins.filter(pl.col("role") == role)
    if role == "train": sel = sel.filter(pl.col("canonical"))
    sel = sel.sort(["lib", "prog", "opt", "block_id", "block_pos"])
    ww = w.filter(pl.col("role") == role)
    if role == "train": ww = ww   # windows.parquet already holds canonical copies only for training
    wmap = defaultdict(dict)
    for lib, prog, opt, bid, s, k, key, width, nb in zip(*[ww[c].to_list() for c in ("lib", "prog", "opt", "block_id", "start_pos", "k", "dfg_key", "width", "n_bytes")]):
        wmap[(lib, prog, opt, bid)][(s, k)] = (key, width, nb)
    builds = {}
    for (lib, prog, opt), g in sel.group_by(["lib", "prog", "opt"], maintain_order=True):
        ln = g["len"].to_list(); cnt = g["count_block"].to_list(); fps = g["fp"].to_list()
        tot = dict(static=float(sum(ln)), dyn_bytes=float(sum(l * c for l, c in zip(ln, cnt))), n_insns=len(ln), dyn_insns=float(sum(cnt)),
                   static_app=float(sum(l for l, f in zip(ln, fps) if f not in train_fps)))
        # cost of evicting one RVC quadrant (bits[1:0] = 0, 1, 2 of the 16-bit encodings) for the 16-bit class
        q = Counter(); qd = Counter(); qa = Counter()
        for l, raw, c, f in zip(ln, g["raw"].to_list(), cnt, fps):
            if l == 2: q[raw & 3] += 2; qd[raw & 3] += 2 * c; qa[raw & 3] += 2 if f not in train_fps else 0
        tot["quadrant_cost"] = {k: (q[k], qd[k], qa[k]) for k in (0, 1, 2)}
        blocks = []
        for (bid,), b in g.group_by(["block_id"], maintain_order=True):
            if b.height < 2: continue
            blocks.append((b.height, wmap.get((lib, prog, opt, bid), {}), b["count_block"].to_list(), b["fp"][0] not in train_fps))
        builds[(lib, prog, opt)] = (blocks, tot)
    return builds

def candidates(w, bits16, bits32, n_entries, ks):
    """key -> (best w, unconstrained static saving on canonical training code) for one dictionary size."""
    tr = w.filter(pl.col("role") == "train")
    per = defaultdict(Counter)   # key -> width -> (bytes, occurrences)
    byt = defaultdict(Counter)
    for key, width, nb in zip(tr["dfg_key"].to_list(), tr["width"].to_list(), tr["n_bytes"].to_list()):
        per[key][width] += 1; byt[key][width] += nb
    best = {}
    for key in per:
        nr, ni = key_shape(key); widths = sorted(per[key]); cum_n = cum_b = 0; bw = None
        for wd in widths:
            cum_n += per[key][wd]; cum_b += byt[key][wd]
            cb = codebytes(n_entries, nr, ni, wd, bits16, bits32)
            if cb is None: break
            sv = cum_b - cb * cum_n
            if bw is None or sv > bw[1]: bw = (wd, sv, cb)
        if bw and bw[1] > 0: best[key] = bw
    return best

def choose(cands, n_entries, train_builds, bits16, bits32, rounds):
    """Top-N by unconstrained saving, refined by the realised saving under the greedy cover."""
    order = sorted(cands.items(), key=lambda kv: -kv[1][1])
    chosen = dict((k, v[0]) for k, v in order[:n_entries]); nxt = n_entries
    for _ in range(rounds):
        # realised saving per entry: run the cover with per-entry attribution
        real = Counter()
        cov = Cover(chosen, bits16, bits32, n_entries)
        for blocks, tot in train_builds.values():
            for n, win, counts, app in blocks:
                i = 0
                while i < n:
                    hit = None
                    for k in (4, 3, 2):
                        x = win.get((i, k))
                        if x is None: continue
                        key, width, nb = x; wv = chosen.get(key)
                        if wv is None or width > wv: continue
                        cb = cov.cb[key]
                        if cb is None or cb >= nb: continue
                        hit = (k, key, nb - cb); break
                    if hit: real[hit[1]] += hit[2]; i += hit[0]
                    else: i += 1
        weak = [k for k in chosen if real[k] <= 0]
        if not weak or nxt >= len(order): break
        for k in weak:
            del chosen[k]
            while nxt < len(order) and order[nxt][0] in chosen: nxt += 1
            if nxt < len(order): chosen[order[nxt][0]] = order[nxt][1][0]; nxt += 1
    return chosen

def evaluate(chosen, builds, bits16, bits32, n_entries):
    """Per-build means of the % rows (as funnel.py) and pooled bits per instruction (as code_lengths.py / F13).
    When the dictionary uses the 16-bit class, the suite-wide cheapest RVC quadrant to evict is charged; if that
    costs more than the 16-bit codewords save, the class is dropped (those entries become 32-bit codewords, or
    unusable) and the result is reported as 32-bit only, with quadrant = None."""
    if bits16 > 0:
        with16 = _evaluate(chosen, builds, bits16, bits32, n_entries); without = _evaluate(chosen, builds, 0, bits32, n_entries)
        return with16 if with16["bits_static"] < without["bits_static"] else without
    return _evaluate(chosen, builds, bits16, bits32, n_entries)

def _evaluate(chosen, builds, bits16, bits32, n_entries):
    cov = Cover(chosen, bits16, bits32, n_entries); per = []; res = {}
    for key, (blocks, tot) in builds.items(): res[key] = (cov.run(blocks), tot)
    uses16 = sum(g["n16"] for g, _ in res.values())
    quad = None
    if uses16 and bits16 > 0:   # pick the quadrant whose eviction costs the fewest static bytes over the suite
        quad = min((0, 1, 2), key=lambda k: sum(tot["quadrant_cost"][k][0] for _, tot in res.values()))
    for key, (g, tot) in res.items():
        qs, qd, qa = tot["quadrant_cost"][quad] if quad is not None else (0, 0, 0)
        st, sa, dy = g["static"] - qs, g["static_app"] - qa, g["dyn_bytes"] - qd
        per.append(dict(static_pct=100 * st / tot["static"], static_app_pct=100 * sa / tot["static_app"] if tot["static_app"] else 0.0,
                        dyn_bytes_pct=100 * dy / tot["dyn_bytes"] if tot["dyn_bytes"] else 0.0,
                        covered_pct=100 * g["insns_covered"] / tot["n_insns"], n16=g["n16"], n32=g["n32"],
                        bytes_after=tot["static"] - st, n_insns=tot["n_insns"], dyn_bytes_after=tot["dyn_bytes"] - dy, dyn_insns=tot["dyn_insns"]))
    m = {k: sum(p[k] for p in per) / len(per) for k in ("static_pct", "static_app_pct", "dyn_bytes_pct", "covered_pct")}
    m["uses16"] = uses16; m["uses32"] = sum(p["n32"] for p in per); m["quadrant"] = quad
    m["bits_static"] = 8 * sum(p["bytes_after"] for p in per) / sum(p["n_insns"] for p in per)
    m["bits_dynamic"] = 8 * sum(p["dyn_bytes_after"] for p in per) / max(sum(p["dyn_insns"] for p in per), 1)
    return m

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ns", default="64,256,1024,4096"); ap.add_argument("--bits16", type=int, default=14)
    ap.add_argument("--bits32", default="25,30", help="usable bits of a 32-bit codeword, comma list: 25 = one major opcode (custom-0), 30 = a whole 32-bit quadrant (upper bound)")
    ap.add_argument("--rounds", type=int, default=2); ap.add_argument("--ks", default="2,3,4")
    a = ap.parse_args(); ks = [int(k) for k in a.ks.split(",")]
    w, ins, train_fps = load(ks)
    print(f"windows: {w.height} (k in {ks}); keys: {w['dfg_key'].n_unique()}", flush=True)
    train_builds = blocks_of(w, ins, train_fps, "train"); held_builds = blocks_of(w, ins, train_fps, "heldout")
    h = ins.filter(pl.col("role") == "heldout")
    rvc_s = float((h["len"] * 8).mean()); rvc_d = float((h["len"] * 8 * h["count_block"]).sum() / h["count_block"].sum())
    rows = [dict(bits16=0, bits32=0, N=0, entries=0, uses16=0, uses32=0, quadrant=None, static_pct=0.0, static_app_pct=0.0, dyn_bytes_pct=0.0, bits_static=round(rvc_s, 3), bits_dynamic=round(rvc_d, 3),
                 covered_pct=0.0, insample_static_pct=0.0, insample_bits_static=None, note="RVC as encoded")]
    for bits16 in sorted({0, a.bits16}):
     for bits32 in [int(x) for x in a.bits32.split(",")]:
      for n in [int(x) for x in a.ns.split(",")]:
        cands = candidates(w, bits16, bits32, n, ks)
        chosen = choose(cands, n, train_builds, bits16, bits32, a.rounds)
        held = evaluate(chosen, held_builds, bits16, bits32, n); ins_ = evaluate(chosen, train_builds, bits16, bits32, n)
        ent = pl.DataFrame([dict(key=k, width=wd, n_roles=key_shape(k)[0], n_imm=key_shape(k)[1], codebytes=codebytes(n, *key_shape(k), wd, bits16, bits32),
                                 train_saving=cands[k][1]) for k, wd in chosen.items()]).sort("train_saving", descending=True)
        ent.write_csv(os.path.join(OUT, f"dictionary_entries_c{bits16}_b{bits32}_N{n}.tsv"), separator="\t")
        rows.append(dict(bits16=bits16, bits32=bits32, N=n, entries=len(chosen), uses16=held["uses16"], uses32=held["uses32"], quadrant=held["quadrant"],
                         static_pct=round(held["static_pct"], 3), static_app_pct=round(held["static_app_pct"], 3),
                         dyn_bytes_pct=round(held["dyn_bytes_pct"], 3), bits_static=round(held["bits_static"], 3), bits_dynamic=round(held["bits_dynamic"], 3),
                         covered_pct=round(held["covered_pct"], 2), insample_static_pct=round(ins_["static_pct"], 3), insample_bits_static=round(ins_["bits_static"], 3),
                         note="32-bit codewords only" if bits16 == 0 else f"16-bit class evicts RVC quadrant {held['quadrant']}"))
        print(f"bits16={bits16} bits32={bits32} N={n}: {len(chosen)} entries ({int((ent['codebytes'] == 2).sum())} in 16 bits); held-out static {held['static_pct']:.2f}% (app-only {held['static_app_pct']:.2f}%), "
              f"dynamic bytes {held['dyn_bytes_pct']:.2f}%, bits/insn {held['bits_static']:.2f} static / {held['bits_dynamic']:.2f} dynamic; in-sample static {ins_['static_pct']:.2f}%", flush=True)
    df = pl.DataFrame(rows); df.write_csv(os.path.join(OUT, "dictionary.tsv"), separator="\t")
    print("\n" + df.to_pandas().to_string(index=False))
    print(f"\nreferences (bits per held-out instruction, static / dynamic): RVC {rvc_s:.1f} / {rvc_d:.1f}; F16 two-class single-instruction dictionary 20.8 / 22.6; "
          f"F16 three-class 18.9 / 21.1; F13 context bound 13.1 / 13.9")

if __name__ == "__main__":
    main()
