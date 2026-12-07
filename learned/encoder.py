"""Week-4 contrastive encoder over window patterns, validated against the canonical dataflow key.

Unit: a distinct window pattern (abstracted text, k = 2..4). Each is tokenised per field (mnemonic, roles,
immediate class) and encoded by a small transformer into a unit vector.

Training signal (supervised contrastive, InfoNCE over a batch):
  level 1-3  patterns with the same canonical dataflow key are positives (strong pull, weight 1.0);
  level 4    patterns whose key agrees after mapping opcodes to families (add/sub/and/or/xor -> alu,
             mul/mulh* -> mul, loads -> ld, stores -> st, shifts -> sh, ...) are weak positives (weight
             LAMBDA_FAMILY) so family variants sit near each other but outside the exact class;
  single-member keys get a synthetic positive view: immediate class perturbed inside its width group or
  commutative sources swapped (both key-preserving), so every anchor has a positive.

Validation gate (the plan's "nearest neighbours must share a dataflow graph"): held-out patterns are the
surface forms that occur in Embench/CoreMark windows and never in training. For each, the nearest
training pattern in the embedding is looked up; we report the fraction sharing the exact key (P@1, P@5),
the fraction sharing the family key, and the same numbers for a character n-gram baseline (so string
similarity alone is ruled out as the explanation).

Outputs: learned/out/encoder_patterns.parquet (pattern_id, key, family_key, embedding), encoder_report.txt.
"""
import os, sys, re, math, random, argparse
from collections import defaultdict, Counter
import numpy as np, polars as pl, torch, torch.nn as nn, torch.nn.functional as F
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "baselines"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "normalize"))
from canon import key_of, parse, COMMUTATIVE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOUT = os.path.join(ROOT, "normalize", "out"); BOUT = os.path.join(ROOT, "baselines", "out"); OUT = os.path.join(ROOT, "learned", "out"); os.makedirs(OUT, exist_ok=True)
DEV = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
LAMBDA_FAMILY = 0.3
FAMILY = {**{m: "alu" for m in ("add", "sub", "and", "or", "xor", "andi", "ori", "xori", "addi")}, **{m: "mul" for m in ("mul", "mulh", "mulhu", "mulhsu")},
          **{m: "div" for m in ("div", "divu", "rem", "remu")}, **{m: "ld" for m in ("lb", "lh", "lw", "lbu", "lhu")}, **{m: "st" for m in ("sb", "sh", "sw")},
          **{m: "sh" for m in ("sll", "srl", "sra", "slli", "srli", "srai")}, **{m: "cmp" for m in ("slt", "sltu", "slti", "sltiu")},
          **{m: "br" for m in ("beq", "bne", "blt", "bge", "bltu", "bgeu")}, "lui": "up", "auipc": "up"}

def family_key(key):
    """Map each mnemonic at the start of a serialised instruction to its family."""
    return " ; ".join(re.sub(r"^(\S+)", lambda m: FAMILY.get(m.group(1), m.group(1)), t) for t in key.split(" ; "))

TOK = re.compile(r"[A-Za-z_.]+|-?\d+|r\d+|[,;()>\[\]+#]")
def tokenise(pattern):
    toks = ["<s>"]
    for ins in pattern.split(" ; "):
        mn, _, ops = ins.partition(" "); toks.append(f"M:{mn}")
        for o in re.split(r"[,()]", ops):
            if o == "": continue
            if re.fullmatch(r"r\d+|x0|ra|sp|gp|tp", o): toks.append(f"R:{o}")
            else: toks.append(f"I:{o}")
        toks.append("<sep>")
    return toks

def augment(pattern):
    """A key-preserving view: perturb one immediate inside its width class, or swap commutative sources."""
    ins = pattern.split(" ; "); idx = list(range(len(ins))); random.shuffle(idx)
    for i in idx:
        t = ins[i]; mn = t.split(" ")[0]
        m = re.search(r",(-?\d+)$|,(-?\d+)\(", t)
        if m and mn not in ("slli", "srli", "srai"):
            v = int(m.group(1) or m.group(2))
            if v == 0: continue                                   # a zero immediate is structural (e.g. 0(rs)); leave it
            cands = [x for x in range(-16, 17) if x != v and x != 0]
            nv = random.choice(cands); ins[i] = t[:m.start()] + ("," + str(nv) + ("(" if m.group(2) else "")) + t[m.end():]; return " ; ".join(ins)
        if mn in COMMUTATIVE:
            m2 = re.fullmatch(rf"{mn} (\S+),(\S+),(\S+)", t)
            if m2 and m2.group(2) != m2.group(3): ins[i] = f"{mn} {m2.group(1)},{m2.group(3)},{m2.group(2)}"; return " ; ".join(ins)
    return pattern

class Enc(nn.Module):
    def __init__(self, vocab, d=128, layers=3, heads=4, out=64, maxlen=48):
        super().__init__(); self.emb = nn.Embedding(vocab, d, padding_idx=0); self.pos = nn.Embedding(maxlen, d)
        layer = nn.TransformerEncoderLayer(d, heads, 4 * d, dropout=0.1, batch_first=True, norm_first=True)
        self.tf = nn.TransformerEncoder(layer, layers); self.proj = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, out))
    def forward(self, x):
        pad = x == 0; h = self.emb(x) + self.pos(torch.arange(x.shape[1], device=x.device))
        h = self.tf(h, src_key_padding_mask=pad); h = (h * (~pad)[..., None]).sum(1) / (~pad).sum(1, keepdim=True)
        return F.normalize(self.proj(h), dim=-1)

def supcon(z, labels, temp=0.1, weights=None):
    """Supervised contrastive loss; labels == -1 are ignored as positives. weights: optional per-pair weight matrix."""
    sim = z @ z.T / temp; n = z.shape[0]; eye = torch.eye(n, dtype=torch.bool, device=z.device)
    sim = sim.masked_fill(eye, -1e9); logp = sim - torch.logsumexp(sim, dim=1, keepdim=True)
    pos = (labels[:, None] == labels[None, :]) & ~eye & (labels[:, None] >= 0)
    if weights is not None: pos_w = pos.float() * weights
    else: pos_w = pos.float()
    has = pos_w.sum(1) > 0
    if not has.any(): return z.sum() * 0
    return -((logp * pos_w).sum(1)[has] / pos_w.sum(1)[has]).mean()

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--epochs", type=int, default=8); ap.add_argument("--batch", type=int, default=512); ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--views", type=int, default=2, help="views per anchor (anchor + key-mates/augmentations)"); ap.add_argument("--temp", type=float, default=0.1)
    ap.add_argument("--d", type=int, default=128); ap.add_argument("--layers", type=int, default=3); ap.add_argument("--tag", default=""); a = ap.parse_args()
    torch.manual_seed(a.seed); random.seed(a.seed); np.random.seed(a.seed)
    w = pl.read_parquet(os.path.join(NOUT, "windows.parquet")); keys = pl.read_parquet(os.path.join(BOUT, "canon_keys.parquet")).drop_nulls("dfg_key")
    tr_pat = w.filter(pl.col("role") == "train").group_by("pattern_id").agg(pl.col("pattern").first(), pl.col("k").first(), pl.col("lib_share").sum().alias("dyn_lib"), (pl.col("n_bytes") * pl.col("static_lib_w")).sum().alias("static_lib"))
    ho_pat = w.filter(pl.col("role") == "heldout").group_by("pattern_id").agg(pl.col("pattern").first(), pl.col("k").first(), pl.col("count_self").sum().alias("heldout_dyn"))
    tr_pat = tr_pat.join(keys.select("pattern_id", "dfg_key"), on="pattern_id"); ho_pat = ho_pat.join(keys.select("pattern_id", "dfg_key"), on="pattern_id")
    ho_novel = ho_pat.filter(~pl.col("pattern_id").is_in(tr_pat["pattern_id"].implode()))   # surface forms never seen in training
    tr_pat = tr_pat.with_columns(pl.col("dfg_key").map_elements(family_key, return_dtype=pl.Utf8).alias("fam_key")); ho_novel = ho_novel.with_columns(pl.col("dfg_key").map_elements(family_key, return_dtype=pl.Utf8).alias("fam_key"))
    print(f"training patterns {tr_pat.height} ({tr_pat['dfg_key'].n_unique()} keys, {tr_pat['fam_key'].n_unique()} family keys); held-out novel patterns {ho_novel.height}, of which key seen in training: {int(ho_novel['dfg_key'].is_in(tr_pat['dfg_key'].implode()).sum())}, family seen: {int(ho_novel['fam_key'].is_in(tr_pat['fam_key'].implode()).sum())}", flush=True)
    # vocab
    vocab = {"<pad>": 0, "<unk>": 1}
    for p in tr_pat["pattern"]:
        for t in tokenise(p): vocab.setdefault(t, len(vocab))
    key_id = {k: i for i, k in enumerate(tr_pat["dfg_key"].unique())}; fam_id = {k: i for i, k in enumerate(tr_pat["fam_key"].unique())}
    pats = tr_pat["pattern"].to_list(); kid = np.array([key_id[k] for k in tr_pat["dfg_key"]]); fid = np.array([fam_id[k] for k in tr_pat["fam_key"]])
    key_members = defaultdict(list)
    for i, k in enumerate(kid): key_members[k].append(i)
    def enc_batch(patterns, maxlen=48):
        ids = [[vocab.get(t, 1) for t in tokenise(p)][:maxlen] for p in patterns]
        x = torch.zeros(len(ids), maxlen, dtype=torch.long)
        for i, s in enumerate(ids): x[i, :len(s)] = torch.tensor(s)
        return x.to(DEV)
    model = Enc(len(vocab), d=a.d, layers=a.layers).to(DEV); opt = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=0.01)
    # sampling: weight anchors by sqrt(dyn_lib + static) so frequent computations shape the space without drowning rare ones
    wts = np.sqrt(tr_pat["dyn_lib"].to_numpy() + tr_pat["static_lib"].to_numpy() + 1e-9); wts /= wts.sum()
    n = len(pats); steps_per_epoch = max(1, n // a.batch); total_steps = steps_per_epoch * a.epochs
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=5e-4, total_steps=total_steps, pct_start=0.1)
    for ep in range(a.epochs):
        tot = 0.0
        for st in range(steps_per_epoch):
            anchors = np.random.choice(n, a.batch // a.views, replace=False, p=wts)
            # for each anchor, views-1 positives: other members of its key when available, augmented views otherwise
            views, labels_k, labels_f = [], [], []
            for i in anchors:
                mem = [m for m in key_members[kid[i]] if m != i]; random.shuffle(mem)
                vs = [pats[i]] + [pats[m] for m in mem[:a.views - 1]]
                while len(vs) < a.views: vs.append(augment(pats[i]))
                views += vs; labels_k += [kid[i]] * a.views; labels_f += [fid[i]] * a.views
            x = enc_batch(views); z = model(x)
            lk = torch.tensor(labels_k, device=DEV); lf = torch.tensor(labels_f, device=DEV)
            same_k = lk[:, None] == lk[None, :]
            loss = supcon(z, lk, temp=a.temp) + LAMBDA_FAMILY * supcon(z, lf, temp=a.temp, weights=(~same_k).float())   # family term only for pairs NOT already exact positives
            opt.zero_grad(); loss.backward(); opt.step(); sched.step(); tot += loss.item()
        print(f"epoch {ep}: loss {tot / steps_per_epoch:.4f}", flush=True)
    # ---- embed everything
    model.eval()
    def embed(patterns):
        out = []
        with torch.no_grad():
            for i in range(0, len(patterns), 2048): out.append(model(enc_batch(patterns[i:i + 2048])).cpu())
        return torch.cat(out).numpy()
    Ztr = embed(pats); Zho = embed(ho_novel["pattern"].to_list())
    # save first: the validation below is the expensive part and must not cost us the model
    torch.save(model.state_dict(), os.path.join(OUT, f"encoder{a.tag}.pt"))
    pl.DataFrame({"pattern_id": tr_pat["pattern_id"], "pattern": pats, "k": tr_pat["k"], "dfg_key": tr_pat["dfg_key"], "fam_key": tr_pat["fam_key"],
                  "dyn_lib": tr_pat["dyn_lib"], "static_lib": tr_pat["static_lib"], "emb": [row.tolist() for row in Ztr]}).write_parquet(os.path.join(OUT, f"encoder_patterns{a.tag}.parquet"))
    print("saved encoder.pt and encoder_patterns.parquet", flush=True)
    # ---- validation gate: nearest training neighbours of novel held-out patterns (chunked: the full matrix would be 36 GB)
    def topk_dense(Q, K, k=5, chunk=256):
        out = np.zeros((Q.shape[0], k), dtype=np.int64)
        for i in range(0, Q.shape[0], chunk):
            s_ = Q[i:i + chunk] @ K.T; out[i:i + chunk] = np.argpartition(-s_, k, axis=1)[:, :k]
            # order the k by similarity
            rows = np.arange(s_.shape[0])[:, None]; out[i:i + chunk] = out[i:i + chunk][rows, np.argsort(-s_[rows, out[i:i + chunk]], axis=1)]
        return out
    top5 = topk_dense(Zho, Ztr)
    hk = np.array([key_id.get(k, -1) for k in ho_novel["dfg_key"]]); hf = np.array([fam_id.get(k, -1) for k in ho_novel["fam_key"]])
    seen = hk >= 0; seen_f = hf >= 0
    p1 = float((kid[top5[:, 0]] == hk)[seen].mean()); p5 = float(np.any(kid[top5] == hk[:, None], axis=1)[seen].mean())
    f1 = float((fid[top5[:, 0]] == hf)[seen_f].mean()); f5 = float(np.any(fid[top5] == hf[:, None], axis=1)[seen_f].mean())
    # character n-gram cosine baseline, chunked over sparse rows
    from sklearn.feature_extraction.text import TfidfVectorizer
    vec = TfidfVectorizer(analyzer="char", ngram_range=(2, 4)); Ttr = vec.fit_transform(pats); Tho = vec.transform(ho_novel["pattern"].to_list())
    btop = np.zeros((Tho.shape[0], 5), dtype=np.int64)
    for i in range(0, Tho.shape[0], 256):
        s_ = (Tho[i:i + 256] @ Ttr.T).toarray(); idx = np.argpartition(-s_, 5, axis=1)[:, :5]; rows = np.arange(s_.shape[0])[:, None]
        btop[i:i + 256] = idx[rows, np.argsort(-s_[rows, idx], axis=1)]
    bp1 = float((kid[btop[:, 0]] == hk)[seen].mean()); bp5 = float(np.any(kid[btop] == hk[:, None], axis=1)[seen].mean()); bf1 = float((fid[btop[:, 0]] == hf)[seen_f].mean())
    lines = [f"training patterns {n}, novel held-out patterns {len(hk)} (key seen in training: {int(seen.sum())}, family seen: {int(seen_f.sum())})",
             f"GATE  nearest-neighbour key agreement (exact level 1-3):  encoder P@1 {p1:.3f}  P@5 {p5:.3f}   | char-ngram baseline P@1 {bp1:.3f} P@5 {bp5:.3f}",
             f"      family agreement (level 4):                         encoder P@1 {f1:.3f}  P@5 {f5:.3f}   | char-ngram baseline P@1 {bf1:.3f}",
             f"      verdict: {'PASS' if p1 >= 0.8 and p1 > bp1 else 'FAIL'} (threshold: P@1 >= 0.80 and above the string baseline)",
             # Every denominator (2026-11-23 review: the two lines above are over the forms whose key, resp. family,
             # exists in training; a form with no key-mate in training cannot be matched, so over all novel forms
             # the scores are lower, and the subset where the family is known but the key is new is the only place
             # the encoder can add something the discrete keys do not already give).
             f"      over ALL {len(hk)} novel held-out forms:  exact P@1 {float(((kid[top5[:, 0]] == hk) & seen).mean()):.3f}   family P@1 {float(((fid[top5[:, 0]] == hf) & seen_f).mean()):.3f}",
             f"      family P@1 where the key is in training ({int(seen.sum())}): {float((fid[top5[:, 0]] == hf)[seen].mean()):.3f};   where the family is in training but the key is not ({int((seen_f & ~seen).sum())}): {float((fid[top5[:, 0]] == hf)[seen_f & ~seen].mean()):.3f}  (gate 0.80)",
             f"      config: epochs={a.epochs} views={a.views} temp={a.temp} d={a.d} layers={a.layers}"]
    hok = ho_novel["k"].to_numpy()
    for kk in (2, 3, 4):
        m = seen & (hok == kk)
        if m.sum(): lines.append(f"      k={kk}: n={int(m.sum())}  encoder P@1 {float((kid[top5[:, 0]] == hk)[m].mean()):.3f}  P@5 {float(np.any(kid[top5] == hk[:, None], axis=1)[m].mean()):.3f}   | baseline P@1 {float((kid[btop[:, 0]] == hk)[m].mean()):.3f}")
    # a few examples
    for i in random.sample(range(len(hk)), 6):
        lines.append(f"  held-out: {ho_novel['pattern'][i]!s:50s} -> nn: {pats[top5[i, 0]]!s:50s} same key: {kid[top5[i, 0]] == hk[i]}")
    txt = "\n".join(lines); print(txt); open(os.path.join(OUT, f"encoder_report{a.tag}.txt"), "w").write(txt)

if __name__ == "__main__":
    main()
