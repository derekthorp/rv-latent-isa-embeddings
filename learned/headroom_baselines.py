"""Count-based baselines for the headroom number, on the same held-out tokens as headroom.py.

joint unigram: the whole instruction shape (mnemonic + registers + immediate class) as one symbol, trained
on canonical training code with add-one smoothing; an unseen shape falls back to the field-wise unigram.
This is the held-out, like-for-like version of the week-2 "whole instruction (unigram)" figure, and the
natural reference for a dictionary encoding with no context. Payload bits are costed exactly as in
headroom.py. Output: learned/out/headroom_baselines.tsv.
"""
import os, sys, math
from collections import Counter, defaultdict
import polars as pl
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from headroom import load, tokens_of
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); OUT = os.path.join(ROOT, "learned", "out")

def main():
    train, held = load("function")
    joint = Counter(); uni = Counter(); pay_cnt = defaultdict(Counter)
    for toks, pay, _, _ in train:
        for t, (c, v) in zip(toks, pay):
            joint[tuple(t)] += 1
            for f in t: uni[f] += 1
            if c is not None: pay_cnt[c][v] += 1
    jt = sum(joint.values()); ut = sum(uni.values()); V = len(uni) + 2; J = len(joint)
    import re
    def payload_bits(c, v):
        if c is None: return 0.0
        m = re.fullmatch(r"[bj](\d+)", c)
        if m: rng = 2 ** (int(m.group(1)) - 1) if int(m.group(1)) > 1 else 1
        elif c in ("s", "g", "lo"): rng = 2 ** 12
        elif c == "u": rng = 2 ** 20
        else: rng = 1
        if rng == 1: return 0.0
        tot = sum(pay_cnt[c].values()); return -math.log2((pay_cnt[c].get(v, 0) + 1) / (tot + rng))
    rows = []
    for toks, pay, cnts, orig in held:
        for t, (c, v), n in zip(toks, pay, cnts):
            key = tuple(t)
            if key in joint: shape = -math.log2(joint[key] / (jt + 1))
            else: shape = -math.log2(1 / (jt + 1)) + sum(-math.log2((uni.get(f, 0) + 1) / (ut + V)) for f in t)   # escape + field-wise backoff
            rows.append((n, shape, payload_bits(c, v)))
    d = pl.DataFrame(rows, schema=["count", "shape", "pay"], orient="row"); w = d["count"].cast(pl.Float64)
    res = dict(baseline="joint unigram (whole-instruction shape, held-out)", shape_static=round(float(d["shape"].mean()), 3), payload_static=round(float(d["pay"].mean()), 3), total_static=round(float((d["shape"] + d["pay"]).mean()), 3),
               shape_dynamic=round(float((d["shape"] * w).sum() / w.sum()), 3), payload_dynamic=round(float((d["pay"] * w).sum() / w.sum()), 3), total_dynamic=round(float(((d["shape"] + d["pay"]) * w).sum() / w.sum()), 3),
               distinct_shapes_train=J, unseen_heldout_frac=round(float(sum(1 for toks, _, _, _ in held for t in toks if tuple(t) not in joint) / d.height), 4))
    r = pl.DataFrame([res]); r.write_csv(os.path.join(OUT, "headroom_baselines.tsv"), separator="\t"); print(r.to_pandas().T.to_string())

if __name__ == "__main__":
    main()
