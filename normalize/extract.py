"""Stage 1: walk every ELF in corpus/builds/*.tsv, decode its executable sections, join the
per-address execution counts, and write normalize/out/instructions.parquet.

One row per instruction occurrence. Columns:
  lib prog opt role          where it came from (role = train | heldout, from corpus/sources.tsv)
  pc len raw                 address, encoded length (2|4), raw encoding
  mnemonic c_mnemonic fmt    base mnemonic after RVC expansion, original compressed mnemonic or null, format
  rd rs1 rs2 imm uimm hint   decoded fields (null when the format has none); uimm = csr*i immediate; hint = spec-reserved hint encoding
  func func_addr func_idx    enclosing function symbol (null if none), its address, its index within the ELF
  section                    section name
  count                      dynamic execution count (0 if never executed in the Spike run)
  is_data                    true for words that do not decode and for zero-halfword padding (kept so the address space is complete)
  role                       train | heldout | excluded (normalize/exclude.tsv lists builds excluded from training with a reason)

Consistency checks (reported, not fatal): executed pcs that do not land on a decoded instruction,
and count-table lengths that disagree with the decoded length.
"""
import csv, os, sys, struct
import pyarrow as pa, pyarrow.parquet as pq
from elftools.elf.elffile import ELFFile
from elftools.elf.constants import SH_FLAGS
from decode import decode

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "normalize", "out"); os.makedirs(OUT, exist_ok=True)

def roles():
    r = {}
    with open(os.path.join(ROOT, "corpus", "sources.tsv")) as f:
        for line in f:
            if line.startswith("#") or not line.strip(): continue
            name, role = line.split("\t")[:2]; r[name] = role
    return r

def load_counts(path):
    counts, lens = {}, {}
    try:
        with open(path + ".pc.tsv") as f:
            for line in f:
                pc, ln, c = line.rstrip("\n").split("\t"); counts[int(pc, 16)] = int(c); lens[int(pc, 16)] = int(ln)
    except FileNotFoundError:
        pass
    return counts, lens

def functions(elf):
    """(addr, size, name) for FUNC symbols, plus GLOBAL NOTYPE text labels when no FUNC covers them (asm
    entry points such as start.S or a trap vector). Local labels inside hand-written assembly are not
    functions. One symbol per address (FUNC preferred, then first by name). Zero-size symbols are sized
    to the next symbol so the code they introduce is attributed to them."""
    funcs = {}
    symtab = elf.get_section_by_name(".symtab")
    if symtab is None: return []
    exec_ranges = [(s["sh_addr"], s["sh_addr"] + s["sh_size"]) for s in elf.iter_sections() if s["sh_flags"] & SH_FLAGS.SHF_EXECINSTR]
    in_exec = lambda a: any(lo <= a < hi for lo, hi in exec_ranges)
    notype = []
    for sym in symtab.iter_symbols():
        t = sym["st_info"]["type"]; b = sym["st_info"]["bind"]; a = sym["st_value"]
        if not sym.name or not in_exec(a): continue
        if t == "STT_FUNC":
            if a not in funcs or (funcs[a][1] == 0 and sym["st_size"]): funcs[a] = [a, sym["st_size"], sym.name]
        elif t == "STT_NOTYPE" and b == "STB_GLOBAL" and not sym.name.startswith((".L", "$")): notype.append([a, 0, sym.name])
    sized = sorted(funcs.values())
    covered = lambda a: any(f[0] <= a < f[0] + f[1] for f in sized if f[1])
    for n in notype:
        if n[0] not in funcs and not covered(n[0]): funcs[n[0]] = n
    out = sorted(funcs.values())
    for i, f in enumerate(out):
        if f[1] == 0:
            nxt = out[i + 1][0] if i + 1 < len(out) else None
            f[1] = (nxt - f[0]) if nxt else 0
    return out

def extract_one(elf_path, counts_path, meta):
    counts, clens = load_counts(counts_path)
    rows = []; problems = {"exec_not_decoded": 0, "len_mismatch": 0, "data_words": 0}
    with open(elf_path, "rb") as fh:
        elf = ELFFile(fh)
        funcs = functions(elf)
        fidx = {f[0]: i for i, f in enumerate(funcs)}
        for sec in elf.iter_sections():
            if not (sec["sh_flags"] & SH_FLAGS.SHF_EXECINSTR) or sec["sh_type"] == "SHT_NOBITS": continue
            base = sec["sh_addr"]; data = sec.data(); n = len(data)
            # function lookup by address: funcs sorted; walk pointer
            fi = 0
            pc = 0
            while pc + 2 <= n:
                addr = base + pc
                while fi + 1 < len(funcs) and funcs[fi + 1][0] <= addr: fi += 1
                f = funcs[fi] if funcs and funcs[fi][0] <= addr < funcs[fi][0] + max(funcs[fi][1], 2) else None
                half = struct.unpack_from("<H", data, pc)[0]
                truncated = (half & 3) == 3 and pc + 4 > n      # a 32-bit encoding cut off by the section end: data
                if (half & 3) == 3 and not truncated: word, ln = struct.unpack_from("<I", data, pc)[0], 4
                else: word, ln = half, 2
                ins = None if (truncated or half == 0) else decode(word, addr)   # 0x0000 halfwords are alignment padding
                c = counts.get(addr, 0)
                if ins is None:
                    problems["data_words"] += 1
                    rows.append(dict(meta, pc=addr, len=ln, raw=word, mnemonic=None, c_mnemonic=None, fmt=None, rd=None, rs1=None, rs2=None, imm=None, uimm=None, hint=False,
                                     func=f[2] if f else None, func_addr=f[0] if f else None, func_idx=fidx[f[0]] if f else None, section=sec.name, count=c, is_data=True))
                    pc += ln; continue
                if addr in clens and clens[addr] != ins.length: problems["len_mismatch"] += 1
                rows.append(dict(meta, pc=addr, len=ins.length, raw=word & (0xffff if ins.length == 2 else 0xffffffff), mnemonic=ins.mnemonic, c_mnemonic=ins.c_mnemonic, fmt=ins.fmt,
                                 rd=ins.rd, rs1=ins.rs1, rs2=ins.rs2, imm=ins.imm, uimm=ins.uimm, hint=ins.hint,
                                 func=f[2] if f else None, func_addr=f[0] if f else None, func_idx=fidx[f[0]] if f else None, section=sec.name, count=c, is_data=False))
                pc += ins.length
    decoded = {r["pc"] for r in rows if not r["is_data"]}
    problems["exec_not_decoded"] = sum(1 for a in counts if a not in decoded)
    problems["exec_insns_outside_elf"] = sum(c for a, c in counts.items() if a not in decoded)
    return rows, problems

SCHEMA = pa.schema([("lib", pa.string()), ("prog", pa.string()), ("opt", pa.string()), ("role", pa.string()),
    ("pc", pa.uint32()), ("len", pa.uint8()), ("raw", pa.uint32()), ("mnemonic", pa.string()), ("c_mnemonic", pa.string()), ("fmt", pa.string()),
    ("rd", pa.uint8()), ("rs1", pa.uint8()), ("rs2", pa.uint8()), ("imm", pa.int64()), ("uimm", pa.uint8()), ("hint", pa.bool_()),
    ("func", pa.string()), ("func_addr", pa.uint32()), ("func_idx", pa.uint32()), ("section", pa.string()), ("count", pa.uint64()), ("is_data", pa.bool_())])

def exclusions():
    ex = {}
    p = os.path.join(ROOT, "normalize", "exclude.tsv")
    if os.path.exists(p):
        with open(p) as f:
            for line in f:
                if line.startswith("#") or not line.strip(): continue
                lib, prog, reason = line.rstrip("\n").split("\t")[:3]; ex[(lib, prog)] = reason
    return ex

def main(libs=None):
    role = roles(); excl = exclusions()
    writer = pq.ParquetWriter(os.path.join(OUT, "instructions.parquet"), SCHEMA, compression="zstd")
    report = []
    bdir = os.path.join(ROOT, "corpus", "builds")
    for mf in sorted(os.listdir(bdir)):
        if not mf.endswith(".tsv"): continue
        lib = mf[:-4]
        if libs and lib not in libs: continue
        with open(os.path.join(bdir, mf)) as f:
            for row in csv.DictReader(f, delimiter="\t"):
                if row["spike_exit"] not in ("0", "NA") or not row["elf"]: continue
                meta = dict(lib=lib, prog=row["prog"], opt=row["opt"], role="excluded" if (lib, row["prog"]) in excl else role.get(lib, "train"))
                rows, probs = extract_one(os.path.join(ROOT, row["elf"]), os.path.join(ROOT, row["counts"]) if row["counts"] else "/nonexistent", meta)
                writer.write_table(pa.Table.from_pylist(rows, schema=SCHEMA))
                report.append((lib, row["prog"], row["opt"], len(rows), sum(r["count"] for r in rows), probs))
                flag = " ".join(f"{k}={v}" for k, v in probs.items() if v)
                print(f"{lib:16s} {row['prog']:16s} {row['opt']:3s} insns={len(rows):7d} executed={sum(r['count'] for r in rows):12d} {flag}", flush=True)
    writer.close()
    with open(os.path.join(OUT, "extract_report.tsv"), "w") as f:
        f.write("lib\tprog\topt\tinsns\texecuted\tdata_words\tlen_mismatch\texec_not_decoded\texec_insns_outside_elf\n")
        for lib, prog, opt, n, ex, p in report:
            f.write(f"{lib}\t{prog}\t{opt}\t{n}\t{ex}\t{p['data_words']}\t{p['len_mismatch']}\t{p['exec_not_decoded']}\t{p['exec_insns_outside_elf']}\n")

if __name__ == "__main__":
    main(sys.argv[1:] or None)
