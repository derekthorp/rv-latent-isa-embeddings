"""Optimal code lengths from corpus frequencies (the Huffman / length-class bound on encoding alone).

Question: how much of the headroom (F13) could a better *fixed-length-class* encoding of single
instructions take, versus RVC's two classes (16/32), versus an unrestricted prefix code? Symbols are the
same instruction shapes as the headroom model (mnemonic, real ABI registers, immediate class), each with
a payload field of p bits for the immediate's value (scaled by the access size for loads and stores, as
RVC does). A shape placed in a length class with field width w covers every instance whose value fits in
w bits and consumes 2^w codepoints of that class. Codes are chosen on canonical training code (static:
one per instruction; dynamic: weighted by execution count) and scored on the held-out suite; an unseen
shape falls back to the 32-bit class.

Schemes:
  one class        32 bits for everything (no compressed forms).
  two classes      16/32 with RVC's split (three quadrants, 3*2^14 codepoints, of 16-bit space); the
                   16-bit class is filled by a greedy multiple-choice knapsack over (shape, width).
  three classes    16/24/32; a few Kraft splits of the code space, best reported.
  unlimited        Huffman code over (shape, exact width) symbols plus a flat p-bit payload.
  entropy          H(shape, width) + E[p]: the floor under the unlimited scheme.

Output: learned/out/code_lengths.tsv and a printed summary. Reference: RVC as encoded (len*8).
"""
import os, sys, math, heapq, re
from collections import Counter, defaultdict
import polars as pl
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "normalize"))
from headroom import tokens_of, imm_class
from abstract import signed_bits
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); OUT = os.path.join(ROOT, "learned", "out")
ACCESS = {"lw": 4, "sw": 4, "lh": 2, "lhu": 2, "sh": 2, "lb": 1, "lbu": 1, "sb": 1}
COLS = ["mnemonic", "fmt", "rd", "rs1", "rs2", "imm", "lo_of_upper"]

def payload_width(mn, fmt, imm, cls):
    """Bits of payload the shape's immediate field must hold for this instance (0 when the class is literal)."""
    if imm is None or cls is None: return 0
    if fmt in ("B", "J"): return max(signed_bits(imm) - 1, 0)          # offsets are even; bit 0 is implicit
    if fmt == "U": return min(signed_bits(imm), 20)
    if fmt in ("CSR", "CSRI", "SYS"): return 0
    if not (cls.startswith("b") or cls in ("s", "g", "lo")): return 0  # literal value is part of the shape
    sz = ACCESS.get(mn, 1)
    v = imm // sz if (sz > 1 and imm % sz == 0) else imm
    return signed_bits(v)

def load():
    ins = pl.read_parquet(os.path.join(NOUT, "instructions.parquet")).filter(~pl.col("is_data"))
    def rows(df):
        out = []
        for r, n in zip(zip(*[df[c].to_list() for c in COLS]), df["count_block"].to_list()):
            toks, (cls, imm) = tokens_of(r)
            out.append((tuple(toks), payload_width(r[0], r[1], imm, cls), n))
        return out
    return rows(ins.filter((pl.col("role") == "train") & pl.col("canonical"))), rows(ins.filter(pl.col("role") == "heldout")), ins

def tables(rows, dynamic):
    """shape -> {width: weight}, from training rows."""
    t = defaultdict(Counter)
    for s, p, n in rows: t[s][p] += (n if dynamic else 1)
    return t

def fill_class(t, budget, excluded=None):
    """Greedy multiple-choice knapsack: choose at most one field width per shape so that sum 2^w <= budget,
    maximising covered weight. Returns shape -> width. `excluded` maps shapes already covered up to a width
    in a shorter class; only instances wider than that count as value here."""
    chosen = {}; heap = []
    def levels(s):
        """(width, cumulative weight covered) for each candidate field width of shape s."""
        base = excluded.get(s, -1) if excluded else -1
        acc = 0.0; cum = []
        for w in sorted(w for w in t[s] if w > base):
            acc += t[s][w]; cum.append((w, acc))
        return cum
    lv = {}
    for s in t:
        L = levels(s)
        if L: lv[s] = L; w, v = L[0]; heapq.heappush(heap, (-(v / 2 ** w), s, 0))
    used = 0
    while heap:
        d, s, k = heapq.heappop(heap)
        w, v = lv[s][k]
        cost = 2 ** w - (2 ** chosen[s] if s in chosen else 0)
        if used + cost > budget: continue                      # wider forms of this shape will not fit either
        used += cost; chosen[s] = w
        if k + 1 < len(lv[s]):
            w2, v2 = lv[s][k + 1]
            heapq.heappush(heap, (-((v2 - v) / (2 ** w2 - 2 ** w)), s, k + 1))
    return chosen, used

def score(rows, classes, dynamic):
    """classes: list of (bits, shape->width) from shortest to longest; everything else is 32 bits."""
    tot = 0.0; wsum = 0.0; short = 0.0
    for s, p, n in rows:
        w = n if dynamic else 1
        bits = 32
        for b, cl in classes:
            if s in cl and p <= cl[s]: bits = b; break
        tot += bits * w; wsum += w
        if classes and bits == classes[0][0]: short += w
    return tot / wsum, short / wsum

def huffman_lengths(weights):
    """Code lengths of a Huffman code over `weights` (dict symbol -> weight)."""
    heap = [(w, i, [sym]) for i, (sym, w) in enumerate(weights.items())]; heapq.heapify(heap)
    length = Counter(); n = len(heap)
    while len(heap) > 1:
        w1, _, s1 = heapq.heappop(heap); w2, _, s2 = heapq.heappop(heap)
        for s in s1 + s2: length[s] += 1
        n += 1; heapq.heappush(heap, (w1 + w2, n, s1 + s2))
    return length

def unlimited(train_rows, held_rows, dynamic):
    weights = Counter()
    for s, p, n in train_rows: weights[(s, p)] += (n if dynamic else 1)
    weights = Counter({k: v for k, v in weights.items() if v > 0})       # never-executed code has no dynamic weight
    weights[("<esc>", 0)] = len(weights)
    L = huffman_lengths(weights)
    W = sum(weights.values()); ent = -sum(v / W * math.log2(v / W) for v in weights.values())
    ep = sum(p * v for (s, p), v in weights.items()) / W
    tot = wsum = 0.0
    for s, p, n in held_rows:
        w = n if dynamic else 1
        bits = (L[(s, p)] + p) if (s, p) in L else (L[("<esc>", 0)] + 32)
        tot += bits * w; wsum += w
    return tot / wsum, ent + ep

def main():
    train, held, ins = load()
    h = ins.filter(pl.col("role") == "heldout")
    rvc_s = float((h["len"] * 8).mean()); rvc_d = float((h["len"] * 8 * h["count_block"]).sum() / h["count_block"].sum())
    rows = [dict(scheme="RVC as encoded (reference)", static=rvc_s, dynamic=rvc_d, static_short=float((h["len"] == 2).mean()),
                 dynamic_short=float(((h["len"] == 2) * h["count_block"]).sum() / h["count_block"].sum()), insample_static=None, insample_dynamic=None)]
    rows.append(dict(scheme="one class (32)", static=32.0, dynamic=32.0, static_short=0.0, dynamic_short=0.0, insample_static=32.0, insample_dynamic=32.0))
    res = {}
    for dyn in (False, True):
        t = tables(train, dyn); key = "dynamic" if dyn else "static"
        # two classes: RVC's three quadrants of 16-bit space
        c16, used = fill_class(t, 3 * 2 ** 14)
        res[("two", key)] = (score(held, [(16, c16)], dyn), score(train, [(16, c16)], dyn), len(c16), used)
        # three classes: 16/24/32 under a few Kraft splits (a of code space to 16, b to 24, rest to 32)
        best = None
        for a, b in ((0.5, 0.25), (0.75, 0.125), (0.25, 0.5), (0.5, 0.375)):
            k16, _ = fill_class(t, int(a * 2 ** 16)); k24, _ = fill_class(t, int(b * 2 ** 24), excluded=k16)
            sc = score(held, [(16, k16), (24, k24)], dyn)
            if best is None or sc[0] < best[0][0]: best = (sc, score(train, [(16, k16), (24, k24)], dyn), f"{a:g}/{b:g}/{1 - a - b:g}")
        res[("three", key)] = best
        res[("unl", key)] = unlimited(train, held, dyn)
    rows.append(dict(scheme="two classes (16/32, corpus-optimal 16-bit dictionary)", static=res[("two", "static")][0][0], dynamic=res[("two", "dynamic")][0][0],
                     static_short=res[("two", "static")][0][1], dynamic_short=res[("two", "dynamic")][0][1],
                     insample_static=res[("two", "static")][1][0], insample_dynamic=res[("two", "dynamic")][1][0]))
    rows.append(dict(scheme=f"three classes (16/24/32; split {res[('three', 'static')][2]} static, {res[('three', 'dynamic')][2]} dynamic)",
                     static=res[("three", "static")][0][0], dynamic=res[("three", "dynamic")][0][0],
                     static_short=res[("three", "static")][0][1], dynamic_short=res[("three", "dynamic")][0][1],
                     insample_static=res[("three", "static")][1][0], insample_dynamic=res[("three", "dynamic")][1][0]))
    rows.append(dict(scheme="unlimited (Huffman over shape+width, flat payload)", static=res[("unl", "static")][0], dynamic=res[("unl", "dynamic")][0],
                     static_short=None, dynamic_short=None, insample_static=res[("unl", "static")][1], insample_dynamic=res[("unl", "dynamic")][1]))
    df = pl.DataFrame(rows).with_columns([pl.col(c).round(3) for c in ("static", "dynamic", "static_short", "dynamic_short", "insample_static", "insample_dynamic")])
    df.write_csv(os.path.join(OUT, "code_lengths.tsv"), separator="\t")
    print(df.to_pandas().to_string(index=False))
    print(f"\nheld-out instructions {len(held)}; training shapes {len(tables(train, False))}; "
          f"16-bit dictionary: {res[('two', 'static')][2]} shapes, {res[('two', 'static')][3]} codepoints (static)")
    print("unlimited row: insample_* columns hold the entropy floor H(shape,width)+E[p] on training, not an in-sample score")
    for k in ("static", "dynamic"):
        ref = rvc_s if k == "static" else rvc_d
        print(f"{k}: RVC {ref:.2f} | two-class optimum {res[('two', k)][0][0]:.2f} ({100 * (1 - res[('two', k)][0][0] / ref):.1f}% fewer bits) | "
              f"three-class {res[('three', k)][0][0]:.2f} ({100 * (1 - res[('three', k)][0][0] / ref):.1f}%) | unlimited {res[('unl', k)][0]:.2f} ({100 * (1 - res[('unl', k)][0] / ref):.1f}%)")

if __name__ == "__main__":
    main()
