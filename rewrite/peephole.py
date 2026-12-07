"""Assembly-level peephole rewriter for the Track A candidates (week 5).

Reads one GCC-generated .s file (rv32imc, ABI register names) and rewrites the frozen patterns of
docs/isa_ext.md into single instructions:

  a1  slli X,A,k ; add D,X,B | add D,B,X   (D = X, B != X, k in 1..3)   -> sh{k}add D,A,B      (Zba)
  a2  add X,A,B ; lw  D,0(X)                (D = X)                       -> .insn r 0x0b,0x2,0x0,D,A,B   (lw.idx)
      add X,A,B ; lbu D,0(X)                (D = X)                       -> .insn r 0x0b,0x4,0x0,D,A,B   (lbu.idx)
  a4  scaled indexed loads (after week 6, docs/isa_ext.md A4), L any of lb lh lw lbu lhu, k in 1..3:
      slli X,I,k ; add X,X,B | add X,B,X ; L D,0(X)   (D = X, B != X)    -> .insn r 0x0b,f3,k<<1,D,I,B   (L.idx.s{k})
      sh{k}add X,I,B ; L D,0(X)                       (D = X; GCC's Zba) -> the same
      add X,A,B ; L D,0(X) for L in lb lh lhu         (D = X)            -> .insn r 0x0b,f3,0x0,D,A,B    (L.idx)
      address (I << k) + B; a4 is tried before a1/a2 so the three-instruction chain is not split by them

The two instructions must be adjacent in the machine code: only blank lines, comments, `.loc` and
`.cfi_*` directives may sit between them (they are kept, after the fused instruction). A label, any other
directive, or a control-transfer instruction ends a block. Matching is greedy left to right and
non-overlapping, as in learned/funnel.py. D = X is what makes the intermediate dead by construction
(docs/isa_ext.md, A1/A2), so no liveness analysis is done. The intermediate register X is the only register
whose final value could differ, and it is overwritten by the pair's second instruction in every pattern.

Every rewritten site is tagged with its abstracted form (registers renamed by first appearance, sources
before destinations, as normalize/abstract.py does) so that the counts can be compared with the frozen
list key by key. The fresh-destination word form `add r2,r0,r1 ; lw r2,0(r2)` is accepted (it is the same
instruction) but was not among the eleven scored keys; it carries its own label.

Week 7 (per-site cycle measurement on Ibex) adds three options that leave the matching untouched:
  --mark TAG    put a local label `__rvs_<pattern>_<n>_<TAG>_<seq>` on every site (n = instructions the site
                replaces, seq = the site's ordinal in this file), so a site's address can be read from the ELF
  --keep        find and mark the sites but emit the original instructions: the same compile, unrewritten, with
                the same site names (the reference binary of a comparison)
  --layout SEED put a 2-byte c.nop in front of about half the functions, chosen by a hash of SEED and the
                function's name: an alternative code layout (every instruction of a padded function moves to the
                other half-word phase of the 32-bit fetch port). The nop is never executed. SEED 0 pads nothing.

usage: peephole.py [--patterns a1,a2] [--stats stats.tsv] [--mark TAG [--keep]] [--layout SEED] in.s out.s
"""
import argparse, hashlib, re, sys
from collections import Counter

ABI = {f"x{i}": n for i, n in enumerate(
    ["zero", "ra", "sp", "gp", "tp", "t0", "t1", "t2", "s0", "s1", "a0", "a1", "a2", "a3", "a4", "a5", "a6", "a7",
     "s2", "s3", "s4", "s5", "s6", "s7", "s8", "s9", "s10", "s11", "t3", "t4", "t5", "t6"])}
ABI["fp"] = "s0"
LITERAL = {"zero": "x0", "ra": "ra", "sp": "sp", "gp": "gp", "tp": "tp"}
CONTROL = {"beq", "bne", "blt", "bge", "bltu", "bgeu", "beqz", "bnez", "blez", "bgez", "bltz", "bgtz", "bgt", "ble", "bgtu", "bleu",
           "j", "jal", "jalr", "jr", "call", "tail", "ret", "ecall", "ebreak", "mret", "sret", "wfi", "fence", "fence.i", "unimp"}
# Debug-only labels GCC emits with -g between instructions (line markers .LMn, var-tracking locations .LVLn,
# lexical blocks .LBBn/.LBEn, CFI labels .LCFIn) are never branch targets (jump targets are .L<digits>), so they do
# not end a block; they are kept, after the fused instruction, like .loc. Every other label ends the block.
TRANSPARENT = re.compile(r"^\s*(\.loc\b|\.cfi_|#|$)|^\.(LM|LVL|LBB|LBE|LCFI)\d+:\s*$")
LABEL = re.compile(r"^([A-Za-z_.$][\w.$]*|\d+):")   # symbolic or numeric local label at column 0
MEM = re.compile(r"^(-?\w*)\((\w+)\)$")
LOADS = {"lw": ("0x2", "lw.idx"), "lbu": ("0x4", "lbu.idx")}
LOADS_ALL = {"lb": "0x0", "lh": "0x1", "lw": "0x2", "lbu": "0x4", "lhu": "0x5"}

def reg(s):
    s = s.strip(); return ABI.get(s, s)

class Insn:
    __slots__ = ("line", "mn", "ops", "raw")
    def __init__(self, line, raw):
        self.line, self.raw = line, raw
        parts = raw.strip().split(None, 1)
        self.mn = parts[0]
        self.ops = [o.strip() for o in parts[1].split(",")] if len(parts) > 1 else []

def classify(text):
    """'label' | 'transparent' | 'hard' (block-ending directive) | Insn."""
    if TRANSPARENT.match(text): return "transparent"
    if LABEL.match(text): return "label"
    if text.lstrip().startswith("."): return "hard"
    ins = Insn(None, text)
    if ins.mn in CONTROL or ins.mn.startswith("b"): return "hard"   # every branch mnemonic starts with b
    return ins

class Renamer:
    def __init__(self): self.m = {}
    def __call__(self, r):
        if r in LITERAL: return LITERAL[r]
        if r not in self.m: self.m[r] = f"r{len(self.m)}"
        return self.m[r]
    def named(self, r): return r in LITERAL or r in self.m

def commutative_order(rn, a, b):
    """abstract.py: the register already named comes first; both named -> lower role first."""
    if rn.named(b) and not rn.named(a): return b, a
    if rn.named(a) and rn.named(b) and a not in LITERAL and b not in LITERAL and rn.m[b] < rn.m[a]: return b, a
    return a, b

def match_a1(i1, i2):
    if i1.mn != "slli" or i2.mn != "add" or len(i1.ops) != 3 or len(i2.ops) != 3: return None
    X, A = reg(i1.ops[0]), reg(i1.ops[1])
    try: k = int(i1.ops[2], 0)
    except ValueError: return None
    if k not in (1, 2, 3): return None
    D, s1, s2 = (reg(o) for o in i2.ops)
    if D != X or D == "zero": return None
    if s1 == X and s2 != X: B = s2
    elif s2 == X and s1 != X: B = s1
    else: return None
    rn = Renamer(); a = rn(A); x = rn(X); p, q = commutative_order(rn, s1, s2); p, q = rn(p), rn(q); d = rn(D)
    form = f"slli {x},{a},{k} ; add {d},{p},{q}"
    return (f"\tsh{k}add\t{D},{A},{B}", "a1", form)

def match_a2(i1, i2):
    if i1.mn != "add" or i2.mn not in LOADS or len(i1.ops) != 3 or len(i2.ops) != 2: return None
    X, A, B = (reg(o) for o in i1.ops)
    m = MEM.match(i2.ops[1].replace(" ", ""))
    if not m or m.group(1) not in ("", "0"): return None
    D, base = reg(i2.ops[0]), reg(m.group(2))
    if base != X or D != X or D == "zero": return None
    rn = Renamer(); p, q = commutative_order(rn, A, B); p, q = rn(p), rn(q); x = rn(X); d = rn(D)
    form = f"add {x},{p},{q} ; {i2.mn} {d},0({x})"
    f3, name = LOADS[i2.mn]
    return (f"\t.insn\tr 0x0b, {f3}, 0x0, {D}, {A}, {B}\t# {name} {D},{A},{B}", "a2", form)

def idx_load(ins, X):
    """ins is `L X,0(X)` for a load width L: return L, else None."""
    if ins.mn not in LOADS_ALL or len(ins.ops) != 2: return None
    m = MEM.match(ins.ops[1].replace(" ", ""))
    if not m or m.group(1) not in ("", "0"): return None
    if reg(m.group(2)) != X or reg(ins.ops[0]) != X or X == "zero": return None
    return ins.mn

def emit_idx(L, D, I, B, k, form):
    name = f"{L}.idx" + (f".s{k}" if k else "")
    return (f"\t.insn\tr 0x0b, {LOADS_ALL[L]}, {hex(k << 1)}, {D}, {I}, {B}\t# {name} {D},{I},{B}", "a4", form)

def match_a4_chain(i1, i2, i3):
    """slli X,I,k ; add X,X,B ; L X,0(X)"""
    a1 = match_a1(i1, i2)
    if not a1: return None
    X, I, k = reg(i1.ops[0]), reg(i1.ops[1]), int(i1.ops[2], 0)
    s1, s2 = reg(i2.ops[1]), reg(i2.ops[2]); B = s2 if s1 == X else s1
    L = idx_load(i3, X)
    if not L: return None
    x = a1[2].split()[1].split(",")[0]          # X's abstract name in the a1 form ("slli r1,r0,k ; ...")
    return emit_idx(L, X, I, B, k, f"{a1[2]} ; {L} {x},0({x})")

def match_a4_pair(i1, i2):
    """sh{k}add X,I,B ; L X,0(X)   or   add X,A,B ; L X,0(X) for L in lb lh lhu"""
    if len(i1.ops) != 3: return None
    X, I, B = (reg(o) for o in i1.ops)
    L = idx_load(i2, X)
    if not L: return None
    rn = Renamer()
    if i1.mn in ("sh1add", "sh2add", "sh3add"):
        k = int(i1.mn[2]); i, b = rn(I), rn(B); x = rn(X)
        return emit_idx(L, X, I, B, k, f"sh{k}add {x},{i},{b} ; {L} {x},0({x})")
    if i1.mn == "add" and L in ("lb", "lh", "lhu"):
        p, q = commutative_order(rn, I, B); p, q = rn(p), rn(q); x = rn(X)
        return emit_idx(L, X, I, B, 0, f"add {x},{p},{q} ; {L} {x},0({x})")
    return None

MATCHERS = {"a1": match_a1, "a2": match_a2}
MATCHERS3 = {"a4": match_a4_chain}     # three-instruction matchers, tried first
MATCHERS["a4"] = match_a4_pair

ARCH_ATTR = re.compile(r'^(\s*\.attribute\s+arch,\s*")([^"]*)(")')

def add_zba(lines):
    """GCC writes `.attribute arch, "rv32i2p1_m..._c..."` at the top of every .s file and gas takes that over the
    command-line -march, so a Zba mnemonic is rejected unless the directive itself names zba. Append `_zba`."""
    out = []
    for l in lines:
        m = ARCH_ATTR.match(l)
        if m and "zba" not in m.group(2): l = f"{m.group(1)}{m.group(2)}_zba{m.group(3)}{l[m.end():]}"
        out.append(l)
    return out

def rewrite(lines, patterns, mark=None, keep=False):
    """Returns (new_lines, Counter[(pattern, form)])."""
    out, stats, i, n = [], Counter(), 0, len(lines)
    seq = [0]
    def site(text, pname, ninsn, original):
        """Lines for one site: its label (mark), then the fused instruction or, with keep, the original lines."""
        if mark is not None:
            out.append(f"__rvs_{pname}_{ninsn}_{mark}_{seq[0]}:"); seq[0] += 1
        if keep: out.extend(original)
        else: out.append(text)
        return not keep
    while i < n:
        c = classify(lines[i])
        if not isinstance(c, Insn): out.append(lines[i]); i += 1; continue
        # find the next instruction in the same block
        j = i + 1; between = []
        while j < n:
            cj = classify(lines[j])
            if cj == "transparent": between.append(lines[j]); j += 1; continue
            break
        hit = None
        if j < n and isinstance(cj, Insn):
            # three-instruction patterns first: the instruction after cj in the same block
            k3 = j + 1; between2 = []
            while k3 < n and classify(lines[k3]) == "transparent": between2.append(lines[k3]); k3 += 1
            if k3 < n and isinstance(ck3 := classify(lines[k3]), Insn):
                for name in patterns:
                    if name in MATCHERS3 and (hit := MATCHERS3[name](c, cj, ck3)):
                        text, pname, form = hit
                        if site(text, pname, 3, lines[i:k3 + 1]): out.extend(between); out.extend(between2)
                        stats[(pname, form)] += 1
                        i = k3 + 1; break
                if hit: continue
            for name in sorted(patterns, key=lambda p: p != "a4"):   # a4 before a1/a2
                hit = MATCHERS[name](c, cj)
                if hit: break
        if hit:
            text, name, form = hit
            if site(text, name, 2, lines[i:j + 1]): out.extend(between)
            stats[(name, form)] += 1; i = j + 1
        else:
            # a pair separated only by a real label (a branch target) is counted, not rewritten: it quantifies
            # what the fusion route (which sees the instruction stream, not labels) can pair and the rewriter cannot
            if j < n and cj == "label":
                k = j
                while k < n and classify(lines[k]) in ("label", "transparent"): k += 1
                if k < n and isinstance(ck := classify(lines[k]), Insn):
                    for name in patterns:
                        b = MATCHERS[name](c, ck)
                        if b: stats[("blocked_by_label_" + name, b[2])] += 1; break
            out.append(lines[i]); i += 1
    if not keep and any(name == "a1" for name, _ in stats): out = add_zba(out)
    return out, stats

FUNC_TYPE = re.compile(r"^\s*\.type\s+([\w.$]+),\s*@function")

def layout(lines, seed):
    """Alternative layout: a c.nop (2 bytes, never executed) before the entry label of about half the functions."""
    if seed in (None, "", "0"): return lines
    out, pending = [], None
    for l in lines:
        m = FUNC_TYPE.match(l)
        if m: pending = m.group(1)
        elif pending and l.startswith(pending + ":"):
            # blake2b, not crc32: a CRC is linear, so two seeds gave identical or exactly complementary pad sets
            # for all names of one length (week-7 review); the first sweep's five layouts were about three.
            if hashlib.blake2b(f"{seed}:{pending}".encode(), digest_size=4).digest()[0] & 1: out.append("\tc.nop\t# layout pad")
            pending = None
        out.append(l)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--patterns", default="a1,a2", help="comma list of a1,a2,a4 or 'none'")
    ap.add_argument("--stats", help="append per-form counts as TSV: file, pattern, form, count")
    ap.add_argument("--mark", help="label every site __rvs_<pattern>_<n>_<MARK>_<seq>")
    ap.add_argument("--keep", action="store_true", help="with --mark: label the sites but do not rewrite them")
    ap.add_argument("--layout", help="layout seed: pad about half the functions with a 2-byte nop (0 = none)")
    ap.add_argument("src"); ap.add_argument("dst")
    a = ap.parse_args()
    if a.keep and a.mark is None: sys.exit("--keep needs --mark")
    patterns = [p for p in a.patterns.split(",") if p and p != "none"]
    for p in patterns:
        if p not in MATCHERS: sys.exit(f"unknown pattern {p}")
    lines = open(a.src).read().split("\n")
    out, stats = rewrite(lines, patterns, a.mark, a.keep)
    out = layout(out, a.layout)
    open(a.dst, "w").write("\n".join(out))
    if a.stats:
        with open(a.stats, "a") as f:
            for (name, form), cnt in sorted(stats.items()): f.write(f"{a.src}\t{name}\t{form}\t{cnt}\n")
    print(f"{a.src}: {sum(stats.values())} sites rewritten", file=sys.stderr)

if __name__ == "__main__":
    main()
