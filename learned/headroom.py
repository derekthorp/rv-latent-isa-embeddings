"""Week-4 headroom: held-out bits per instruction under a context model.

Shannon bound: an encoding that exploits a given context cannot beat the cross-entropy of a predictor using
that context. We train a small autoregressive transformer over FIELD tokens (one token each for mnemonic,
rd, rs1, rs2 and the immediate's class) on the canonical training code and measure bits per instruction on
the held-out suite. Register tokens are the real ABI registers (the encoding spends bits on them), so this
bounds an encoding of the actual binaries. The immediate's exact value inside its class is costed with a
training-set distribution per class (cross-entropy, smoothed), so shape bits + payload bits is a bound on
the whole instruction, directly comparable with the 22.7 bits/instruction the RVC mix actually spends.

Context: --context function (previous instructions anywhere in the function stream) or block (reset at
basic-block boundaries). Static = mean over held-out instructions; dynamic = weighted by execution count.

Outputs: learned/out/headroom_<context>.tsv (per-origin numbers) and a summary print.
"""
import os, sys, math, argparse, random, re
from collections import Counter, defaultdict
import numpy as np, polars as pl, torch, torch.nn as nn
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "normalize"))
from abstract import imm_token, signed_bits
from decode import ABI

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); OUT = os.path.join(ROOT, "learned", "out"); os.makedirs(OUT, exist_ok=True)
DEV = torch.device("mps" if torch.backends.mps.is_available() else "cpu")

def imm_class(mn, fmt, imm, rs1, lo):
    if imm is None: return None
    if fmt in ("B", "J"): return f"j{signed_bits(imm)}"
    return imm_token(mn, fmt, imm, rs1, lo)

def tokens_of(row):
    """Field tokens for one instruction and the (class, value) of its immediate for payload costing."""
    mn, fmt, rd, rs1, rs2, imm, lo = row
    toks = [f"M:{mn}"]
    if fmt in ("R", "I", "U", "J", "CSR", "CSRI") and rd is not None: toks.append(f"D:{ABI[rd]}")
    if fmt in ("R", "I", "S", "B", "CSR") and rs1 is not None: toks.append(f"A:{ABI[rs1]}")
    if fmt in ("R", "S", "B") and rs2 is not None: toks.append(f"B:{ABI[rs2]}")
    c = imm_class(mn, fmt, imm, rs1, lo)
    if c is not None: toks.append(f"I:{c}")
    return toks, (c, imm)

def load(context):
    ins = pl.read_parquet(os.path.join(NOUT, "instructions.parquet")).filter(~pl.col("is_data"))
    cols = ["mnemonic", "fmt", "rd", "rs1", "rs2", "imm", "lo_of_upper"]
    seg = "block_id" if context == "block" else "func_addr"
    def seqs(df):
        df = df.sort(["lib", "prog", "opt", "pc"])
        out = []
        for key, g in df.group_by(["lib", "prog", "opt", seg], maintain_order=True):
            rows = list(zip(*[g[c].to_list() for c in cols]))
            toks, pay = zip(*[tokens_of(r) for r in rows])
            out.append((toks, pay, g["count_block"].to_list(), g["origin"].to_list()))
        return out
    train = seqs(ins.filter((pl.col("role") == "train") & pl.col("canonical")))
    held = seqs(ins.filter(pl.col("role") == "heldout"))
    return train, held

class LM(nn.Module):
    def __init__(self, vocab, d=128, layers=4, heads=4, ctx=256):
        super().__init__()
        self.emb = nn.Embedding(vocab, d); self.pos = nn.Embedding(ctx, d)
        layer = nn.TransformerEncoderLayer(d, heads, 4 * d, dropout=0.1, batch_first=True, norm_first=True)
        self.tf = nn.TransformerEncoder(layer, layers); self.out = nn.Linear(d, vocab); self.ctx = ctx
    def forward(self, x, segs):
        T = x.shape[1]
        h = self.emb(x) + self.pos(torch.arange(T, device=x.device))
        causal = torch.triu(torch.ones(T, T, dtype=torch.bool, device=x.device), 1)
        same = segs[:, :, None] == segs[:, None, :]                 # B x T x T
        mask = causal[None] | ~same                                  # True = blocked
        mask = mask.repeat_interleave(self.tf.layers[0].self_attn.num_heads, 0)
        return self.out(self.tf(h, mask=mask))

def pack(seqs, vocab, ctx, seg_offset=0):
    """Concatenate instruction sequences into ctx-length chunks with a segment id per token (context never
    crosses a segment). Returns token ids, segment ids, and per-token (instruction index) bookkeeping."""
    ids, segs, inst_idx = [], [], []   # inst_idx: global instruction counter per token (for per-instruction sums)
    n_inst = 0
    for s, (toks, _, _, _) in enumerate(seqs):
        for t in toks:
            for f in t:
                ids.append(vocab[f]); segs.append(s + seg_offset); inst_idx.append(n_inst)
            n_inst += 1
    chunks = []
    for i in range(0, len(ids), ctx - 1):
        a, b = ids[i:i + ctx], segs[i:i + ctx]; c = inst_idx[i:i + ctx]
        if len(a) < 2: continue
        chunks.append((a, b, c))
    return chunks, n_inst

def to_batch(chunks, ctx, pad_id):
    B = len(chunks); x = torch.full((B, ctx), pad_id, dtype=torch.long); sg = torch.full((B, ctx), -1, dtype=torch.long); L = []
    for i, (a, b, _) in enumerate(chunks):
        x[i, :len(a)] = torch.tensor(a); sg[i, :len(b)] = torch.tensor(b); L.append(len(a))
    return x, sg, L

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--context", default="function", choices=["function", "block"]); ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--ctx", type=int, default=256); ap.add_argument("--batch", type=int, default=48); ap.add_argument("--seed", type=int, default=0); a = ap.parse_args()
    torch.manual_seed(a.seed); random.seed(a.seed)
    train, held = load(a.context)
    print(f"context={a.context}: train sequences {len(train)}, held-out sequences {len(held)}", flush=True)
    # vocabulary from training tokens (+ UNK for held-out tokens never seen)
    cnt = Counter(f for toks, _, _, _ in train for t in toks for f in t)
    vocab = {"<pad>": 0, "<unk>": 1}
    for f in sorted(cnt): vocab[f] = len(vocab)
    V = len(vocab); print(f"vocab {V} field tokens", flush=True)
    vget = lambda f: vocab.get(f, 1)
    def encode(seqs): return [([ [vget(f) for f in t] for t in toks ], pay, cnts, orig) for toks, pay, cnts, orig in seqs]
    # payload model: P(value | class) from training, static-weighted, add-one smoothed; fallback = class range
    pay_cnt = defaultdict(Counter)
    for _, pay, _, _ in train:
        for c, v in pay:
            if c is not None: pay_cnt[c][v] += 1
    def payload_bits(c, v):
        if c is None: return 0.0
        tot = sum(pay_cnt[c].values()); k = len(pay_cnt[c])
        m = re.fullmatch(r"[bj](\d+)", c)
        if m: rng = 2 ** (int(m.group(1)) - 1) if int(m.group(1)) > 1 else 1   # width class: half the range needs exactly that width
        elif c in ("s", "g", "lo"): rng = 2 ** 12
        elif c == "u": rng = 2 ** 20
        else: rng = 1                    # literal small immediates, shift amounts, CSR names: the class IS the value
        if rng == 1: return 0.0
        p = (pay_cnt[c].get(v, 0) + 1) / (tot + rng)   # add-one over the class range
        return -math.log2(p)
    # ---- pack
    random.shuffle(train); nval = max(1, len(train) // 20); val, trn = train[:nval], train[nval:]
    chunks_tr, _ = pack(trn, vocab if False else {k: v for k, v in vocab.items()}, a.ctx)
    chunks_va, _ = pack(val, vocab, a.ctx, seg_offset=10**7); chunks_ho, n_ho = pack(held, vocab, a.ctx, seg_offset=2 * 10**7)
    print(f"train chunks {len(chunks_tr)} ({sum(len(c[0]) for c in chunks_tr)} tokens), val {len(chunks_va)}, held-out {len(chunks_ho)} ({n_ho} instructions)", flush=True)
    # ---- train
    model = LM(V, ctx=a.ctx).to(DEV); opt = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=0.01)
    lossf = nn.CrossEntropyLoss(ignore_index=0, reduction="sum")
    def run_eval(chunks):
        model.eval(); tot_nll = 0.0; tot_tok = 0
        with torch.no_grad():
            for i in range(0, len(chunks), a.batch):
                x, sg, L = to_batch(chunks[i:i + a.batch], a.ctx, 0); x, sg = x.to(DEV), sg.to(DEV)
                logits = model(x[:, :-1], sg[:, :-1]); y = x[:, 1:].clone(); y[sg[:, 1:] != sg[:, :-1]] = 0   # first token of a segment is not predicted
                tot_nll += lossf(logits.reshape(-1, V), y.reshape(-1)).item(); tot_tok += int((y != 0).sum())
        model.train(); return tot_nll / math.log(2) / max(tot_tok, 1)
    steps = 0
    for ep in range(a.epochs):
        random.shuffle(chunks_tr)
        for i in range(0, len(chunks_tr), a.batch):
            x, sg, L = to_batch(chunks_tr[i:i + a.batch], a.ctx, 0); x, sg = x.to(DEV), sg.to(DEV)
            logits = model(x[:, :-1], sg[:, :-1]); y = x[:, 1:].clone(); y[sg[:, 1:] != sg[:, :-1]] = 0
            loss = lossf(logits.reshape(-1, V), y.reshape(-1)) / max(int((y != 0).sum()), 1)
            opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0); opt.step(); steps += 1
            if steps % 200 == 0: print(f"  ep{ep} step{steps} train bits/token {loss.item() / math.log(2):.3f}", flush=True)
        print(f"epoch {ep}: val bits/token {run_eval(chunks_va):.3f}", flush=True)
    torch.save({"state": model.state_dict(), "vocab": vocab}, os.path.join(OUT, f"headroom_{a.context}.pt"))
    # ---- count-based baselines on the same held-out tokens: unigram and bigram over field tokens (add-one smoothed, trained on canonical training code)
    uni = Counter(); big = Counter(); bctx = Counter()
    for toks, _, _, _ in train:
        prev = "<s>"
        for t in toks:
            for f in t: uni[f] += 1; big[(prev, f)] += 1; bctx[prev] += 1; prev = f
    utot = sum(uni.values())
    def uni_bits(f): return -math.log2((uni.get(f, 0) + 1) / (utot + V))
    def big_bits(prev, f): return -math.log2((big.get((prev, f), 0) + 1) / (bctx.get(prev, 0) + V))
    base = []
    for toks, pay, cnts, orig in held:
        prev = "<s>"
        for j, t in enumerate(toks):
            u = sum(uni_bits(f) for f in t); b = 0.0
            for f in t: b += big_bits(prev, f); prev = f
            base.append((cnts[j], u, b, payload_bits(*pay[j])))
    bd = pl.DataFrame(base, schema=["count", "uni", "big", "pay"], orient="row"); bw = bd["count"].cast(pl.Float64)
    print(f"held-out baselines, bits/instruction: unigram shape {bd['uni'].mean():.3f} static / {(bd['uni']*bw).sum()/bw.sum():.3f} dynamic; bigram shape {bd['big'].mean():.3f} / {(bd['big']*bw).sum()/bw.sum():.3f}; payload {bd['pay'].mean():.3f} / {(bd['pay']*bw).sum()/bw.sum():.3f}")
    # ---- held-out per-instruction bits: shape (model) + payload, static and dynamic, by origin
    model.eval(); rows = []
    with torch.no_grad():
        # per-token NLL on held-out, mapped back to instructions
        inst_shape = defaultdict(float)
        for i in range(0, len(chunks_ho), a.batch):
            batch = chunks_ho[i:i + a.batch]; x, sg, L = to_batch(batch, a.ctx, 0); x, sg = x.to(DEV), sg.to(DEV)
            logits = model(x[:, :-1], sg[:, :-1]); lp = torch.log_softmax(logits, -1)
            y = x[:, 1:]; nll = -lp.gather(-1, y[..., None])[..., 0] / math.log(2)
            first = (sg[:, 1:] != sg[:, :-1])
            for bi, (ids, segs, inst) in enumerate(batch):
                for t in range(1, len(ids)):
                    if first[bi, t - 1]: continue        # segment-first token: unpredicted (costed below as unigram)
                    inst_shape[inst[t]] += float(nll[bi, t - 1])
        # the first token of each segment (a mnemonic) is costed at its training unigram probability
        mn_cnt = Counter(t[0] for toks, _, _, _ in train for t in toks); mn_tot = sum(mn_cnt.values())
        gi = 0; per = []
        for toks, pay, cnts, orig in held:
            for j, t in enumerate(toks):
                shape = inst_shape.get(gi, 0.0)
                if j == 0: shape += -math.log2((mn_cnt.get(t[0], 0) + 1) / (mn_tot + len(mn_cnt)))
                per.append((orig[j], cnts[j], shape, payload_bits(*pay[j]))); gi += 1
    d = pl.DataFrame(per, schema=["origin", "count", "shape_bits", "payload_bits"], orient="row").with_columns((pl.col("shape_bits") + pl.col("payload_bits")).alias("total_bits"))
    def summ(df, label):
        w = df["count"].cast(pl.Float64)
        return dict(context=a.context, subset=label, n=df.height,
                    shape_static=round(float(df["shape_bits"].mean()), 3), payload_static=round(float(df["payload_bits"].mean()), 3), total_static=round(float(df["total_bits"].mean()), 3),
                    shape_dynamic=round(float((df["shape_bits"] * w).sum() / w.sum()), 3), payload_dynamic=round(float((df["payload_bits"] * w).sum() / w.sum()), 3), total_dynamic=round(float((df["total_bits"] * w).sum() / w.sum()), 3))
    res = [summ(d, "all")] + [summ(d.filter(pl.col("origin") == o), o) for o in ("app", "libc", "libgcc", "libm") if d.filter(pl.col("origin") == o).height]
    res.append(dict(context=a.context, subset="BASELINE unigram", n=bd.height, shape_static=round(float(bd["uni"].mean()), 3), payload_static=round(float(bd["pay"].mean()), 3), total_static=round(float((bd["uni"] + bd["pay"]).mean()), 3),
                    shape_dynamic=round(float((bd["uni"] * bw).sum() / bw.sum()), 3), payload_dynamic=round(float((bd["pay"] * bw).sum() / bw.sum()), 3), total_dynamic=round(float(((bd["uni"] + bd["pay"]) * bw).sum() / bw.sum()), 3)))
    res.append(dict(context=a.context, subset="BASELINE bigram", n=bd.height, shape_static=round(float(bd["big"].mean()), 3), payload_static=round(float(bd["pay"].mean()), 3), total_static=round(float((bd["big"] + bd["pay"]).mean()), 3),
                    shape_dynamic=round(float((bd["big"] * bw).sum() / bw.sum()), 3), payload_dynamic=round(float((bd["pay"] * bw).sum() / bw.sum()), 3), total_dynamic=round(float(((bd["big"] + bd["pay"]) * bw).sum() / bw.sum()), 3)))
    r = pl.DataFrame(res); r.write_csv(os.path.join(OUT, f"headroom_{a.context}.tsv"), separator="\t")
    print("\nheld-out bits per instruction (shape = fields under context; payload = immediate value within class; total = bound on the whole instruction)")
    print(r.to_pandas().to_string(index=False))
    print("reference: RVC mix as encoded = 22.74 bits/instruction (static, training); unigram shape entropy = 14.4 static / 12.1 dynamic")

if __name__ == "__main__":
    main()
