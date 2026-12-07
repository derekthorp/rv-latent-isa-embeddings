#!/usr/bin/env python3
"""Week 7: does the ranking of candidate instructions depend on the core? (research question 3, F28)

One candidate list (learned/candidate_scan.py: the patterns ranked on the TRAINING libraries), one set of
programs (the 38 Embench-IoT builds as they run on Ibex, ibex/build/embench/base-L0) and one set of execution
counts (the per-PC retirement counts of the timed region, ibex/build/profile/base-L0-x0). Each candidate is
scored as % of a program's cycles saved on five cores:

  ibex2    Ibex "small", 2-stage: measured. For every site the per-PC profile gives the cycles each of its
           instructions costs on that core; merging the site into one instruction saves the cycles of all but
           its anchor (the memory access if it has one, else its last instruction).
  ibex3    the same core with the writeback stage (3-stage; profile base-L0-x0-wb), same rule.
           The rule is checked against the built families, whose saving is measured directly
           (ibex/site_profile.py): see `validation` in the output.
  rocket   llvm-mca, -mcpu=rocket-rv32: 5-stage in-order, one instruction per cycle
  p470     llvm-mca, -mcpu=sifive-p470: out-of-order, 3 wide
  nanhu    llvm-mca, -mcpu=xiangshan-nanhu: out-of-order, 6 wide
           llvm-mca repeats a block as a loop and reports steady-state cycles per iteration (the measure of
           Ithemal and GRANITE); a program's cycles are the count-weighted sum over its basic blocks, and a
           candidate's saving is the change when its sites are replaced by one real instruction of the same
           kind (Zba sh{k}add, Zbb, T-Head's indexed and post-increment loads, which LLVM models). The models
           have no fetch stage, no branch prediction and no cache, so the instruction route and the fusion
           route are one number there. The out-of-order models are RV64 cores given the same RV32 code.

Candidates with no single-instruction equivalent LLVM can schedule (load-op, mv;mv) are scored on the Ibex
cores only. Output: costmodel/out/scores.tsv (candidate x core, mean % over builds), per_build.tsv, and the
rank table with a bootstrap over builds (costmodel/rank.py).
"""
import glob
import os
import re
import subprocess
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, f"{ROOT}/learned")
import candidate_scan as cs   # disasm(), PATTERNS

MCA = os.environ.get("LLVM_MCA", "/opt/homebrew/opt/llvm/bin/llvm-mca")
OUT = f"{ROOT}/costmodel/out"
PROF = f"{ROOT}/ibex/build/profile"; ELFS = f"{ROOT}/ibex/build/embench/base-L0"
MCA_CORES = [("rocket", "riscv32", "rocket-rv32"), ("p470", "riscv64", "sifive-p470"), ("nanhu", "riscv64", "xiangshan-nanhu")]
ATTR = "+m,+c,+zicsr,+zba,+zbb,+xtheadmemidx,+xtheadba"
ITER = 100
REJECTED = defaultdict(int)     # lines LLVM's assembler refused, by mnemonic
SKIPPED = defaultdict(int)      # instructions a core model has no scheduling data for (llvm-mca leaves them out)
LOAD = {"lw": "th.lrw", "lbu": "th.lrbu", "lhu": "th.lrhu", "lh": "th.lrh", "lb": "th.lrb"}
BR = {"beq", "bne", "blt", "bge", "bltu", "bgeu"}
MEMOPS = {"lw", "lh", "lb", "lbu", "lhu", "sw", "sh", "sb"}


def other(ins, X):
    """the source of `op D,s1,s2` that is not X"""
    return ins[2][2] if ins[2][1] == X else ins[2][1]


def replacement(name, w):
    """One assembly line standing for the fused site, or None when LLVM has nothing of the kind."""
    a = w[0]; X = a[2][0]
    if name.startswith("A1") or name.startswith("wide shift-add"):
        k = min(int(a[2][2], 0), 3)                      # shift 4..31: scheduled as sh3add (same unit and latency)
        return f"sh{k}add {X}, {a[2][1]}, {other(w[1], X)}"
    if name.startswith("A2") or name.startswith("indexed load"):
        return f"{LOAD[w[1][1]]} {X}, {a[2][1]}, {a[2][2]}, 0"     # a non-zero offset is scheduled like offset 0
    if name.startswith("scaled"):
        return f"{LOAD[w[2][1]]} {X}, {other(w[1], X)}, {a[2][1]}, {int(a[2][2], 0)}"
    if name.startswith("zext.h"): return f"zext.h {X}, {a[2][1]}"
    if name.startswith("sext.h"): return f"sext.h {X}, {a[2][1]}"
    if name.startswith("sext.b"): return f"sext.b {X}, {a[2][1]}"
    if name.startswith("andn"):
        op = {"and": "andn", "or": "orn", "xor": "xnor"}[w[1][1]]
        return f"{op} {w[1][2][0]}, {other(w[1], X)}, {a[2][1]}"
    if name.startswith("lui;addi"): return f"addi {X}, x0, 1"       # one ALU micro-op with no register source
    if name.startswith("auipc;addi"): return f"auipc {X}, 0"
    if name.startswith("store with post-increment"):
        st = a if a[1] in cs.STORES else w[1]; base = cs.mem(st[2][1])[1]
        return f"th.{st[1]}ia {st[2][0]}, ({base}), 4, 0"
    if name.startswith("post-increment"):
        base = cs.mem(a[2][1])[1]
        return f"{LOAD[a[1]].replace('th.lr', 'th.l')}ia {X}, ({base}), 4, 0"
    return None


def asm(ins):
    """One instruction (pc, mnemonic, operands, size) as LLVM assembly; control transfers jump to the region's
    own label so the text assembles, keeping the registers they read."""
    _, mn, o, _ = ins
    reg = lambda s: s if re.fullmatch(r"x\d+", s) else "x0"
    if mn in BR: return f"{mn} {o[0]}, {o[1]}, @L"
    if mn in ("c.beqz", "c.bnez"): return f"{'beq' if mn == 'c.beqz' else 'bne'} {o[0]}, x0, @L"
    if mn == "jal": return f"jal {reg(o[0])}, @L"
    if mn == "c.j": return "jal x0, @L"
    if mn == "c.jal": return "jal x1, @L"
    if mn == "c.jr": return f"jalr x0, 0({o[0]})"
    if mn == "c.jalr": return f"jalr x1, 0({o[0]})"
    if mn == "c.addi16sp": return f"addi x2, x2, {o[-1]}"
    if mn == "c.addi4spn": return f"addi {o[0]}, x2, {o[-1]}"
    if mn == "c.nop": return "addi x0, x0, 0"
    if mn in ("lui", "auipc"): return f"{mn} {o[0]}, {int(o[1], 0) & 0xfffff}"
    return f"{mn} " + ", ".join(o)


def blocks_of(ins, cnt):
    """Maximal runs of adjacent executed instructions with one execution count and no internal control transfer."""
    out, cur = [], []
    for k, i in enumerate(ins):
        c = cnt.get(i[0], 0)
        if cur and (c != cnt.get(cur[-1][0], 0) or i[0] != cur[-1][0] + cur[-1][3]):
            out.append(cur); cur = []
        if c == 0: continue
        cur.append(i)
        if i[1] in BR or i[1].startswith(("c.b", "c.j", "jal")) or i[1] in ("ecall", "ebreak", "mret", "c.ebreak"):
            out.append(cur); cur = []
    if cur: out.append(cur)
    return out


def match(block, n, f):
    """Greedy non-overlapping sites of one pattern inside a block -> list of start indices."""
    hits, i = [], 0
    while i + n <= len(block):
        try: ok = f(*block[i:i + n])
        except (IndexError, ValueError, TypeError): ok = False
        if ok: hits.append(i); i += n
        else: i += 1
    return hits


# A core model without scheduling data for an instruction gets a stand-in of the same kind. rocket-rv32 has
# none for Zba; the first version let llvm-mca skip the instruction, which doubled A1's score there (review).
STANDIN = {"rocket-rv32": [(re.compile(r"^sh[123]add "), "add ")]}


def run_mca(regions, triple, cpu):
    regions = [[next((pat.sub(rep, l) for pat, rep in STANDIN.get(cpu, []) if pat.match(l)), l) for l in r] for r in regions]
    """regions: list of line lists -> cycles per iteration for each. A line LLVM rejects is replaced by a nop
    (counted) and the batch retried, so one odd instruction cannot sink a program."""
    bad = 0
    for _ in range(200):
        text = []
        for k, lines in enumerate(regions):
            text.append(f"# LLVM-MCA-BEGIN r{k}"); text.append(f"L{k}:"); text += ["  " + l.replace("@L", f"L{k}") for l in lines]; text.append("# LLVM-MCA-END")
        path = f"{OUT}/_mca_{os.getpid()}.s"
        open(path, "w").write("\n".join(text) + "\n")
        p = subprocess.run([MCA, f"-mtriple={triple}", f"-mcpu={cpu}", f"-mattr={ATTR}", f"-iterations={ITER}",
                            "-instruction-info=false", "-resource-pressure=false", path], capture_output=True, text=True)
        if p.returncode == 0:
            cyc = [int(x) for x in re.findall(r"Total Cycles:\s+(\d+)", p.stdout)]
            os.remove(path)
            assert len(cyc) == len(regions), (len(cyc), len(regions))
            return [c / ITER for c in cyc], bad
        if "unsupported instruction" in p.stderr:
            # never skip: llvm-mca would drop the instruction and the variant would look two instructions shorter
            raise RuntimeError(f"{cpu}: an instruction has no scheduling data; add a stand-in in STANDIN")
        m = re.search(r":(\d+):\d+: error", p.stderr)
        if not m: raise RuntimeError("\n".join(l for l in p.stderr.splitlines() if "error" in l.lower())[:800] or p.stderr[-800:])
        ln = int(m.group(1)) - 1; k = -1; pos = 0     # map the file line back to (region, line)
        for k, lines in enumerate(regions):
            if pos + 2 <= ln < pos + 2 + len(lines):
                REJECTED[regions[k][ln - pos - 2].split()[0]] += 1
                regions[k][ln - pos - 2] = "addi x0, x0, 0"; bad += 1; break
            pos += len(lines) + 3
        else: raise RuntimeError(p.stderr[:500])
    raise RuntimeError("too many rejected lines")


def load_profile(path):
    n, cyc = defaultdict(int), defaultdict(int)
    with open(path) as f:
        f.readline(); f.readline()
        for line in f:
            p = line.split("\t"); n[int(p[0], 16)] += int(p[3]); cyc[int(p[0], 16)] += int(p[4])
    return n, cyc


def main():
    os.makedirs(OUT, exist_ok=True)
    ibex = [("ibex2", "base-L0-x0"), ("ibex3", "base-L0-x0-wb")]
    ibex = [(c, d) for c, d in ibex if os.path.isdir(f"{PROF}/{d}")]
    cores = [c for c, _ in ibex] + [c for c, _, _ in MCA_CORES]
    names = [p[0] for p in cs.PATTERNS]
    per_build = []      # (opt, prog, candidate, core, pct, executions)
    rejected = 0
    only = os.environ.get("ONLY")       # e.g. ONLY=crc32 for a quick check
    for pf in sorted(glob.glob(f"{PROF}/base-L0-x0/*/*.tsv")):
        if only and only not in pf: continue
        opt, prog = pf.split("/")[-2], os.path.basename(pf)[:-4]
        ins = cs.disasm(f"{ELFS}/{opt}/{prog}.elf")
        cnt, _ = load_profile(pf)
        blocks = blocks_of(ins, cnt)
        sites = {name: [(b, match(blk, n, f)) for b, blk in enumerate(blocks)] for name, n, f, _ in cs.PATTERNS}
        nins = {name: n for name, n, f, _ in cs.PATTERNS}
        execs = {name: sum(cnt[blocks[b][i][0]] for b, hs in sites[name] for i in hs) for name in names}
        # Ibex cores: measured cycles of the absorbed instructions
        for core, d in ibex:
            n_c, cyc = load_profile(f"{PROF}/{d}/{opt}/{prog}.tsv")
            total = sum(cyc.values())
            for name in names:
                saved = 0
                for b, hs in sites[name]:
                    for i in hs:
                        w = blocks[b][i:i + nins[name]]
                        anchor = next((x for x in w if x[1] in MEMOPS), w[-1])
                        # at most one cycle per absorbed retirement: a stall or a branch-target fetch charged
                        # to the absorbed instruction is not removed by merging it (week-7 review)
                        saved += sum(min(cyc.get(x[0], 0), n_c.get(x[0], 0)) for x in w if x is not anchor)
                per_build.append((opt, prog, name, core, 100 * saved / total, execs[name]))
        # llvm-mca cores: every executed block once, plus one variant per (candidate, block with sites)
        regions = [[asm(x) for x in blk] for blk in blocks]; index = []
        for name in names:
            for b, hs in sites[name]:
                if not hs: continue
                blk = blocks[b]; lines = []; i = 0; ok = True
                while i < len(blk):
                    if i in hs:
                        r = replacement(name, blk[i:i + nins[name]])
                        if r is None: ok = False; break
                        lines.append(r); i += nins[name]
                    else: lines.append(asm(blk[i])); i += 1
                if ok: index.append((name, b, len(regions))); regions.append(lines)
        for core, triple, cpu in MCA_CORES:
            cyc, bad = run_mca([list(r) for r in regions], triple, cpu); rejected += bad
            weight = [cnt[blk[0][0]] for blk in blocks]
            total = sum(w * c for w, c in zip(weight, cyc[:len(blocks)]))
            saved = defaultdict(float)
            for name, b, k in index: saved[name] += weight[b] * (cyc[b] - cyc[k])
            for name in names:
                # LLVM gives a post-increment access one latency for both results, so the bumped pointer arrives
                # with the load data (4-5 cycles); neither out-of-order core implements the instruction, and the
                # score is an artefact of that default. Not scored there (review: between 0 and +0.7%).
                if "post-increment" in name and core in ("p470", "nanhu"): continue
                if replacement_exists(name): per_build.append((opt, prog, name, core, 100 * saved[name] / total, execs[name]))
        print(f"{opt} {prog}: {len(blocks)} blocks, {len(regions) - len(blocks)} variants", flush=True)
    with open(f"{OUT}/per_build.tsv", "w") as f:
        f.write("opt\tprog\tcandidate\tcore\tpct_cycles\texecutions\n")
        for r in per_build: f.write(f"{r[0]}\t{r[1]}\t{r[2]}\t{r[3]}\t{r[4]:.5f}\t{r[5]}\n")
    print("assembler refused, by mnemonic:", dict(REJECTED))
    print(f"llvm-mca rejected {rejected} instruction lines (replaced by nops) -> {os.path.relpath(OUT)}/per_build.tsv; cores: {cores}")


def replacement_exists(name):
    return not (name.startswith("load-op") or name.startswith("mv;mv") or name.startswith("lui;load"))


if __name__ == "__main__":
    main()
