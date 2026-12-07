"""Operand abstraction shared by the dedup and window stages.

Registers: x0, ra, sp, gp, tp stay literal (they carry meaning: zero, return address, stack, the
global pointer used by gp-relative addressing, thread pointer). Every other register is renamed by
order of first appearance within the unit being abstracted (r0, r1, ...), scanning each
instruction's sources before its destination.

Immediates: shift amounts stay literal (shift-by-2 is a real idiom). Branch and jump offsets and
U-type uppers are dropped entirely: they are link-time addresses. The low half of an address built by
lui/auipc (an I/S immediate whose base register was just written by lui/auipc) is the single token "lo",
and stack / global-pointer offsets (base sp / gp) are the single tokens "s" / "g": these values are layout
artefacts that fragment one idiom into hundreds of keys. Other immediates stay literal in
[-IMM_LITERAL_MAX, IMM_LITERAL_MAX] (increments, masks) and are otherwise bucketed by the number of
signed bits they need (b5, b6, b12, ...). CSR numbers stay literal.

Commutative R-type operations (add, and, or, xor, mul, mulh, mulhu) have their two sources ordered so the
register already named in the window comes first; `add rd,rs,new` and `add rd,new,rs` are one pattern.
"""
from decode import CSR_NAMES

LITERAL_REGS = {0: "x0", 1: "ra", 2: "sp", 3: "gp", 4: "tp"}
IMM_LITERAL_MAX = 16
SHIFTS = {"slli", "srli", "srai"}
LOADS = {"lb", "lh", "lw", "lbu", "lhu"}
STORES = {"sb", "sh", "sw"}
CALLER_SAVED_TEMPS = {5, 6, 7, 28, 29, 30, 31} | set(range(12, 18))   # t0-t6, a2-a7: dead at a return

def signed_bits(v: int) -> int:
    """Smallest two's-complement width that holds v."""
    return 1 if v in (0, -1) else (v.bit_length() + 1 if v >= 0 else (-v - 1).bit_length() + 1)

COMMUTATIVE = {"add", "and", "or", "xor", "mul", "mulh", "mulhu"}

def imm_token(mnemonic, fmt, imm, rs1=None, lo=False):
    if imm is None or fmt in ("B", "J"): return None
    if mnemonic in SHIFTS: return str(imm)
    if fmt == "U": return "u"
    if lo and fmt in ("I", "S"): return "lo"
    if fmt in ("I", "S") and rs1 == 2: return "s"
    if fmt in ("I", "S") and rs1 == 3: return "g"
    if fmt in ("CSR", "CSRI"): return CSR_NAMES.get(imm, f"0x{imm:x}")
    if fmt == "SYS": return None
    if -IMM_LITERAL_MAX <= imm <= IMM_LITERAL_MAX: return str(imm)
    return f"b{signed_bits(imm)}"

class Renamer:
    def __init__(self): self.map = {}
    def reg(self, r):
        if r is None: return None
        if r in LITERAL_REGS: return LITERAL_REGS[r]
        if r not in self.map: self.map[r] = f"r{len(self.map)}"
        return self.map[r]

def insn_text(mn, fmt, rd, rs1, rs2, imm, rn: Renamer, uimm=None, lo=False) -> str:
    """One abstracted instruction. Sources are renamed before the destination."""
    it = imm_token(mn, fmt, imm, rs1, lo)
    # register moves come in two spellings (c.mv expands to add rd,x0,rs2; uncompressed code uses addi rd,rs,0)
    if mn == "add" and fmt == "R" and rs1 == 0: a = rn.reg(rs2); return f"mv {rn.reg(rd)},{a}"
    if mn == "add" and fmt == "R" and rs2 == 0: a = rn.reg(rs1); return f"mv {rn.reg(rd)},{a}"
    if mn == "addi" and imm == 0 and rs1 not in (0, None): a = rn.reg(rs1); return f"mv {rn.reg(rd)},{a}"
    if fmt == "R":
        if mn in COMMUTATIVE and (rs2 in rn.map or rs2 in LITERAL_REGS) and not (rs1 in rn.map or rs1 in LITERAL_REGS): rs1, rs2 = rs2, rs1
        elif mn in COMMUTATIVE and rs1 in rn.map and rs2 in rn.map and rn.map[rs2] < rn.map[rs1]: rs1, rs2 = rs2, rs1
        a, b = rn.reg(rs1), rn.reg(rs2); return f"{mn} {rn.reg(rd)},{a},{b}"
    if fmt == "I":
        a = rn.reg(rs1)
        if mn in LOADS: return f"{mn} {rn.reg(rd)},{it}({a})"
        if mn == "jalr": return f"jalr {rn.reg(rd)},{a},{it}"
        return f"{mn} {rn.reg(rd)},{a},{it}"
    if fmt == "S":
        a, b = rn.reg(rs1), rn.reg(rs2); return f"{mn} {b},{it}({a})"
    if fmt == "B":
        a, b = rn.reg(rs1), rn.reg(rs2); return f"{mn} {a},{b}"
    if fmt == "U": return f"{mn} {rn.reg(rd)},{it}"
    if fmt == "J": return f"jal {rn.reg(rd)}"
    if fmt == "CSR":
        a = rn.reg(rs1); return f"{mn} {rn.reg(rd)},{it},{a}"
    if fmt == "CSRI": return f"{mn} {rn.reg(rd)},{it},{uimm}"
    return mn

def reads_of(fmt, rs1, rs2):
    r = []
    if fmt in ("R", "I", "S", "B", "CSR") and rs1 not in (None, 0): r.append(rs1)
    if fmt in ("R", "S", "B") and rs2 not in (None, 0): r.append(rs2)
    return r

def write_of(fmt, rd):
    return rd if fmt in ("R", "I", "U", "J", "CSR", "CSRI") and rd not in (None, 0) else None
