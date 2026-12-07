"""Field-exact decoder for RV32IMC + Zicsr (+ the privileged instructions that appear in the
bare-metal images). Every compressed instruction is expanded to its base-ISA form so that RVC's
hand-picked subset is not baked into what we learn; the original length and mnemonic are kept.

decode(word, pc) -> Insn or None (None = not a recognised instruction; the caller treats the bytes
as data / unimp).
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional

ABI = ["zero","ra","sp","gp","tp","t0","t1","t2","s0","s1","a0","a1","a2","a3","a4","a5","a6","a7",
       "s2","s3","s4","s5","s6","s7","s8","s9","s10","s11","t3","t4","t5","t6"]

CSR_NAMES = {0x017:"jvt",0x000:"ustatus",0x004:"uie",0x005:"utvec",0x040:"uscratch",0x041:"uepc",0x042:"ucause",0x043:"utval",0x044:"uip",
    0x100:"sstatus",0x104:"sie",0x105:"stvec",0x106:"scounteren",0x140:"sscratch",0x141:"sepc",0x142:"scause",0x143:"stval",0x144:"sip",0x180:"satp",
    0x300:"mstatus",0x301:"misa",0x302:"medeleg",0x303:"mideleg",0x304:"mie",0x305:"mtvec",0x306:"mcounteren",0x310:"mstatush",
    0x340:"mscratch",0x341:"mepc",0x342:"mcause",0x343:"mtval",0x344:"mip",0x34a:"mtinst",0x34b:"mtval2",
    0xb00:"mcycle",0xb02:"minstret",0xb80:"mcycleh",0xb82:"minstreth",0x320:"mcountinhibit",
    0xc00:"cycle",0xc01:"time",0xc02:"instret",0xc80:"cycleh",0xc81:"timeh",0xc82:"instreth",
    0xf11:"mvendorid",0xf12:"marchid",0xf13:"mimpid",0xf14:"mhartid",0xf15:"mconfigptr",0x7a0:"tselect",0x7a1:"tdata1",0x7a2:"tdata2",0x7a3:"tdata3",0x7b0:"dcsr",0x7b1:"dpc",0x7b2:"dscratch0",0x7b3:"dscratch1",0x30a:"menvcfg",0x31a:"menvcfgh",0x747:"mseccfg",0x757:"mseccfgh"}
for i in range(16): CSR_NAMES[0x3a0+i] = f"pmpcfg{i}"
for i in range(64): CSR_NAMES[0x3b0+i] = f"pmpaddr{i}"
for i in range(3, 32):
    CSR_NAMES[0xb00+i] = f"mhpmcounter{i}"; CSR_NAMES[0xb80+i] = f"mhpmcounter{i}h"
    CSR_NAMES[0x320+i] = f"mhpmevent{i}"; CSR_NAMES[0xc00+i] = f"hpmcounter{i}"; CSR_NAMES[0xc80+i] = f"hpmcounter{i}h"

def sext(v: int, bits: int) -> int:
    return v - (1 << bits) if v & (1 << (bits - 1)) else v

def bits(x: int, hi: int, lo: int) -> int:
    return (x >> lo) & ((1 << (hi - lo + 1)) - 1)

@dataclass
class Insn:
    pc: int
    raw: int
    length: int                 # 2 or 4 bytes as encoded
    mnemonic: str               # base-ISA mnemonic after expansion (e.g. "addi" for c.addi)
    fmt: str                    # R I S B U J CSR CSRI SYS
    rd: Optional[int] = None
    rs1: Optional[int] = None
    rs2: Optional[int] = None
    imm: Optional[int] = None   # sign-extended immediate / shamt / csr number
    c_mnemonic: Optional[str] = None   # original compressed mnemonic, if the encoding was 16-bit
    uimm: Optional[int] = None         # 5-bit zero-extended immediate of csrr*i (lives in the rs1 field)
    hint: bool = False          # encodings the spec reserves as hints (c.nop with imm, rd=x0 writes, ...)
    @property
    def compressed(self): return self.length == 2
    @property
    def is_branch(self): return self.fmt == "B"
    @property
    def is_jump(self): return self.mnemonic in ("jal", "jalr")
    @property
    def is_call(self): return self.is_jump and self.rd not in (None, 0)
    @property
    def is_return(self): return self.mnemonic == "jalr" and self.rd == 0 and self.rs1 == 1 and self.imm == 0
    @property
    def is_indirect(self): return self.mnemonic == "jalr"
    @property
    def ends_block(self):
        return self.is_branch or self.is_jump or self.mnemonic in ("ecall","ebreak","mret","sret","uret","wfi","unimp")
    def target(self) -> Optional[int]:
        """Absolute target of a direct branch/jump, else None."""
        if self.fmt in ("B", "J"): return (self.pc + self.imm) & 0xffffffff
        return None
    def reads(self) -> list[int]:
        r = []
        if self.fmt in ("R","I","S","B","CSR") and self.rs1 is not None: r.append(self.rs1)
        if self.fmt in ("R","S","B") and self.rs2 is not None: r.append(self.rs2)
        return [x for x in r if x != 0]
    def writes(self) -> Optional[int]:
        return self.rd if self.rd not in (None, 0) else None

# ---------------------------------------------------------------- 32-bit decoding
OPIMM = {0:"addi",2:"slti",3:"sltiu",4:"xori",6:"ori",7:"andi"}
OP    = {(0,0):"add",(0,0x20):"sub",(1,0):"sll",(2,0):"slt",(3,0):"sltu",(4,0):"xor",(5,0):"srl",(5,0x20):"sra",(6,0):"or",(7,0):"and",
         (0,1):"mul",(1,1):"mulh",(2,1):"mulhsu",(3,1):"mulhu",(4,1):"div",(5,1):"divu",(6,1):"rem",(7,1):"remu"}
LOAD  = {0:"lb",1:"lh",2:"lw",4:"lbu",5:"lhu"}
STORE = {0:"sb",1:"sh",2:"sw"}
BRANCH= {0:"beq",1:"bne",4:"blt",5:"bge",6:"bltu",7:"bgeu"}
CSR   = {1:"csrrw",2:"csrrs",3:"csrrc",5:"csrrwi",6:"csrrsi",7:"csrrci"}
SYS   = {0x000:"ecall",0x001:"ebreak",0x302:"mret",0x102:"sret",0x002:"uret",0x105:"wfi",0x7b2:"dret"}

def decode32(w: int, pc: int) -> Optional[Insn]:
    op = w & 0x7f; rd = bits(w,11,7); f3 = bits(w,14,12); rs1 = bits(w,19,15); rs2 = bits(w,24,20); f7 = bits(w,31,25)
    if op == 0x13:  # OP-IMM
        if f3 == 1:
            if f7 != 0: return None
            return Insn(pc,w,4,"slli","I",rd,rs1,None,rs2)
        if f3 == 5:
            if f7 == 0: return Insn(pc,w,4,"srli","I",rd,rs1,None,rs2)
            if f7 == 0x20: return Insn(pc,w,4,"srai","I",rd,rs1,None,rs2)
            return None
        return Insn(pc,w,4,OPIMM[f3],"I",rd,rs1,None,sext(bits(w,31,20),12))
    if op == 0x33:
        m = OP.get((f3,f7)); return Insn(pc,w,4,m,"R",rd,rs1,rs2) if m else None
    if op == 0x03:
        m = LOAD.get(f3); return Insn(pc,w,4,m,"I",rd,rs1,None,sext(bits(w,31,20),12)) if m else None
    if op == 0x23:
        m = STORE.get(f3)
        if not m: return None
        imm = sext((bits(w,31,25)<<5)|bits(w,11,7),12); return Insn(pc,w,4,m,"S",None,rs1,rs2,imm)
    if op == 0x63:
        m = BRANCH.get(f3)
        if not m: return None
        imm = sext((bits(w,31,31)<<12)|(bits(w,7,7)<<11)|(bits(w,30,25)<<5)|(bits(w,11,8)<<1),13)
        return Insn(pc,w,4,m,"B",None,rs1,rs2,imm)
    if op == 0x37: return Insn(pc,w,4,"lui","U",rd,None,None,sext(bits(w,31,12),20))
    if op == 0x17: return Insn(pc,w,4,"auipc","U",rd,None,None,sext(bits(w,31,12),20))
    if op == 0x6f:
        imm = sext((bits(w,31,31)<<20)|(bits(w,19,12)<<12)|(bits(w,20,20)<<11)|(bits(w,30,21)<<1),21)
        return Insn(pc,w,4,"jal","J",rd,None,None,imm)
    if op == 0x67:
        return Insn(pc,w,4,"jalr","I",rd,rs1,None,sext(bits(w,31,20),12)) if f3 == 0 else None
    if op == 0x73:
        if f3 == 0:
            m = SYS.get(bits(w,31,20))
            if m and rd == 0 and rs1 == 0: return Insn(pc,w,4,m,"SYS")
            if bits(w,31,25) == 0x09 and rd == 0: return Insn(pc,w,4,"sfence.vma","SYS",None,rs1,rs2)
            return None
        m = CSR.get(f3)
        if not m: return None
        csr = bits(w,31,20)
        if f3 >= 5: return Insn(pc,w,4,m,"CSRI",rd,None,None,csr,hint=False).with_uimm(rs1)
        return Insn(pc,w,4,m,"CSR",rd,rs1,None,csr)
    if op == 0x0f:
        if f3 == 0: return Insn(pc,w,4,"fence","SYS",rd,rs1,None,bits(w,27,20))
        if f3 == 1: return Insn(pc,w,4,"fence.i","SYS",rd,rs1,None,0)
        return None
    return None

def _with_uimm(self, u):
    self.uimm = u; return self
Insn.with_uimm = _with_uimm

# ---------------------------------------------------------------- 16-bit decoding (RVC, RV32)
def decode16(h: int, pc: int) -> Optional[Insn]:
    if h == 0: return Insn(pc,h,2,"unimp","SYS",c_mnemonic="c.unimp")
    q = h & 3; f3 = bits(h,15,13)
    rdp = 8 + bits(h,4,2); rs1p = 8 + bits(h,9,7); rs2p = rdp; rd = bits(h,11,7); rs2 = bits(h,6,2)
    if q == 0:
        if f3 == 0:
            imm = (bits(h,10,7)<<6)|(bits(h,12,11)<<4)|(bits(h,5,5)<<3)|(bits(h,6,6)<<2)
            if imm == 0: return None   # reserved
            return Insn(pc,h,2,"addi","I",rdp,2,None,imm,c_mnemonic="c.addi4spn")
        if f3 == 2:
            imm = (bits(h,5,5)<<6)|(bits(h,12,10)<<3)|(bits(h,6,6)<<2)
            return Insn(pc,h,2,"lw","I",rdp,rs1p,None,imm,c_mnemonic="c.lw")
        if f3 == 6:
            imm = (bits(h,5,5)<<6)|(bits(h,12,10)<<3)|(bits(h,6,6)<<2)
            return Insn(pc,h,2,"sw","S",None,rs1p,rs2p,imm,c_mnemonic="c.sw")
        return None  # FP loads/stores: not in rv32imc
    if q == 1:
        imm6 = sext((bits(h,12,12)<<5)|bits(h,6,2),6)
        if f3 == 0:
            if rd == 0: return Insn(pc,h,2,"addi","I",0,0,None,imm6,c_mnemonic="c.nop",hint=imm6!=0)
            return Insn(pc,h,2,"addi","I",rd,rd,None,imm6,c_mnemonic="c.addi",hint=imm6==0)
        if f3 == 1 or f3 == 5:
            imm = sext((bits(h,12,12)<<11)|(bits(h,8,8)<<10)|(bits(h,10,9)<<8)|(bits(h,6,6)<<7)|(bits(h,7,7)<<6)|(bits(h,2,2)<<5)|(bits(h,11,11)<<4)|(bits(h,5,3)<<1),12)
            return Insn(pc,h,2,"jal","J",1 if f3==1 else 0,None,None,imm,c_mnemonic="c.jal" if f3==1 else "c.j")
        if f3 == 2: return Insn(pc,h,2,"addi","I",rd,0,None,imm6,c_mnemonic="c.li",hint=rd==0)
        if f3 == 3:
            if rd == 2:
                imm = sext((bits(h,12,12)<<9)|(bits(h,4,3)<<7)|(bits(h,5,5)<<6)|(bits(h,2,2)<<5)|(bits(h,6,6)<<4),10)
                if imm == 0: return None
                return Insn(pc,h,2,"addi","I",2,2,None,imm,c_mnemonic="c.addi16sp")
            if imm6 == 0: return None
            return Insn(pc,h,2,"lui","U",rd,None,None,imm6,c_mnemonic="c.lui",hint=rd==0)
        if f3 == 4:
            f2 = bits(h,11,10)
            if f2 == 0:
                sh = (bits(h,12,12)<<5)|bits(h,6,2)
                if sh >= 32: return None
                return Insn(pc,h,2,"srli","I",rs1p,rs1p,None,sh,c_mnemonic="c.srli",hint=sh==0)
            if f2 == 1:
                sh = (bits(h,12,12)<<5)|bits(h,6,2)
                if sh >= 32: return None
                return Insn(pc,h,2,"srai","I",rs1p,rs1p,None,sh,c_mnemonic="c.srai",hint=sh==0)
            if f2 == 2: return Insn(pc,h,2,"andi","I",rs1p,rs1p,None,imm6,c_mnemonic="c.andi")
            if bits(h,12,12) == 0:
                m = ["sub","xor","or","and"][bits(h,6,5)]
                return Insn(pc,h,2,m,"R",rs1p,rs1p,rs2p,c_mnemonic="c."+m)
            return None  # c.subw/c.addw are RV64
        if f3 in (6,7):
            imm = sext((bits(h,12,12)<<8)|(bits(h,6,5)<<6)|(bits(h,2,2)<<5)|(bits(h,11,10)<<3)|(bits(h,4,3)<<1),9)
            return Insn(pc,h,2,"beq" if f3==6 else "bne","B",None,rs1p,0,imm,c_mnemonic="c.beqz" if f3==6 else "c.bnez")
    if q == 2:
        if f3 == 0:
            sh = (bits(h,12,12)<<5)|bits(h,6,2)
            if sh >= 32: return None
            return Insn(pc,h,2,"slli","I",rd,rd,None,sh,c_mnemonic="c.slli",hint=(sh==0 or rd==0))
        if f3 == 2:
            imm = (bits(h,3,2)<<6)|(bits(h,12,12)<<5)|(bits(h,6,4)<<2)
            if rd == 0: return None
            return Insn(pc,h,2,"lw","I",rd,2,None,imm,c_mnemonic="c.lwsp")
        if f3 == 4:
            if bits(h,12,12) == 0:
                if rs2 == 0:
                    if rd == 0: return None
                    return Insn(pc,h,2,"jalr","I",0,rd,None,0,c_mnemonic="c.jr")
                return Insn(pc,h,2,"add","R",rd,0,rs2,c_mnemonic="c.mv",hint=rd==0)
            if rs2 == 0:
                if rd == 0: return Insn(pc,h,2,"ebreak","SYS",c_mnemonic="c.ebreak")
                return Insn(pc,h,2,"jalr","I",1,rd,None,0,c_mnemonic="c.jalr")
            return Insn(pc,h,2,"add","R",rd,rd,rs2,c_mnemonic="c.add",hint=rd==0)
        if f3 == 6:
            imm = (bits(h,8,7)<<6)|(bits(h,12,9)<<2)
            return Insn(pc,h,2,"sw","S",None,2,rs2,imm,c_mnemonic="c.swsp")
        return None  # c.fldsp/c.flwsp/c.fsdsp/c.fswsp
    return None

def decode(word: int, pc: int) -> Optional[Insn]:
    """word holds at least 2 bytes little-endian (4 if the low two bits are 11)."""
    if (word & 3) != 3: return decode16(word & 0xffff, pc)
    if (word & 0x1f) == 0x1f: return None   # 48-bit+ encodings: not supported
    return decode32(word & 0xffffffff, pc)

# ---------------------------------------------------------------- rendering (objdump -M no-aliases style)
def _hex(v): return f"{v:x}"
def render(i: Insn) -> str:
    """Render in the compressed spelling if compressed, else base spelling, matching objdump -M no-aliases."""
    r = lambda x: ABI[x]
    if i.c_mnemonic:
        m = i.c_mnemonic
        if m in ("c.unimp","c.ebreak"): return m
        if m == "c.nop": return f"c.addi zero,{i.imm}"   # objdump -M no-aliases spelling
        if m == "c.addi4spn": return f"c.addi4spn {r(i.rd)},sp,{i.imm}"
        if m in ("c.lw",): return f"c.lw {r(i.rd)},{i.imm}({r(i.rs1)})"
        if m == "c.sw": return f"c.sw {r(i.rs2)},{i.imm}({r(i.rs1)})"
        if m == "c.lwsp": return f"c.lwsp {r(i.rd)},{i.imm}(sp)"
        if m == "c.swsp": return f"c.swsp {r(i.rs2)},{i.imm}(sp)"
        if m == "c.addi": return f"c.addi {r(i.rd)},{i.imm}"
        if m == "c.addi16sp": return f"c.addi16sp sp,{i.imm}"
        if m == "c.li": return f"c.li {r(i.rd)},{i.imm}"
        if m == "c.lui": return f"c.lui {r(i.rd)},0x{i.imm & 0xfffff:x}"
        if m in ("c.srli","c.srai","c.slli"): return f"{m} {r(i.rd)},0x{i.imm:x}"
        if m == "c.andi": return f"c.andi {r(i.rd)},{i.imm}"
        if m in ("c.sub","c.xor","c.or","c.and","c.add"): return f"{m} {r(i.rd)},{r(i.rs2)}"
        if m == "c.mv": return f"c.mv {r(i.rd)},{r(i.rs2)}"
        if m in ("c.j","c.jal"): return f"{m} {_hex(i.target())}"
        if m in ("c.beqz","c.bnez"): return f"{m} {r(i.rs1)},{_hex(i.target())}"
        if m in ("c.jr","c.jalr"): return f"{m} {r(i.rs1)}"
        return m
    m = i.mnemonic
    if i.fmt == "R": return f"{m} {r(i.rd)},{r(i.rs1)},{r(i.rs2)}"
    if i.fmt == "I":
        if m in ("slli","srli","srai"): return f"{m} {r(i.rd)},{r(i.rs1)},0x{i.imm:x}"
        if m in LOAD.values(): return f"{m} {r(i.rd)},{i.imm}({r(i.rs1)})"
        if m == "jalr": return f"jalr {r(i.rd)},{i.imm}({r(i.rs1)})"
        return f"{m} {r(i.rd)},{r(i.rs1)},{i.imm}"
    if i.fmt == "S": return f"{m} {r(i.rs2)},{i.imm}({r(i.rs1)})"
    if i.fmt == "B": return f"{m} {r(i.rs1)},{r(i.rs2)},{_hex(i.target())}"
    if i.fmt == "U": return f"{m} {r(i.rd)},0x{i.imm & 0xfffff:x}"
    if i.fmt == "J": return f"jal {r(i.rd)},{_hex(i.target())}"
    if i.fmt == "CSR": return f"{m} {r(i.rd)},{CSR_NAMES.get(i.imm, '0x%x' % i.imm)},{r(i.rs1)}"
    if i.fmt == "CSRI": return f"{m} {r(i.rd)},{CSR_NAMES.get(i.imm, '0x%x' % i.imm)},{i.uimm}"
    if m == "fence":
        if i.imm == 0xff: return "fence"
        pred = "".join(c for c,b in zip("iorw",(8,4,2,1)) if (i.imm>>4) & b); succ = "".join(c for c,b in zip("iorw",(8,4,2,1)) if i.imm & b)
        return f"fence {pred},{succ}"
    if m == "sfence.vma": return f"sfence.vma {r(i.rs1)},{r(i.rs2)}"
    return m
