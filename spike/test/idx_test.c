/* Unit test for the custom-0 indexed loads and the Zba shift-adds (docs/isa_ext.md), written with .insn so
 * it assembles with the plain rv32imc toolchain. Run under pk on toolchain/spike-ext with
 * --isa=rv32imac_zba_xrvlat: prints "PASS n" and exits 0. On the unpatched Spike (or without _xrvlat) the
 * first lw.idx is an illegal instruction and pk aborts, which is the expected negative result.
 * Covers: every rd/rs1/rs2 relationship the rewriter produces (rd = rs1, rd = rs2, rd fresh, rs1 = rs2),
 * negative indices (two's-complement wrap of the address add), the sign extension of lw and the zero
 * extension of lbu, x0 as an operand, and that rs1/rs2 are not modified. After week 6 (A4): every width
 * (lb lh lw lbu lhu) at every scale k = 0..3, address (rs1 << k) + rs2, against the C load, including a
 * negative scaled index and rd = rs1 / rd = rs2; and that funct7 values outside 0000kk0 stay illegal is
 * left to the Ibex tests (pk aborts on the first illegal instruction). */
#include <stdio.h>
#include <stdint.h>
#include <string.h>

#define LW_IDX(rd, rs1, rs2)  __asm__ volatile(".insn r 0x0b, 0x2, 0x0, %0, %1, %2" : "=r"(rd) : "r"(rs1), "r"(rs2) : "memory")
#define LBU_IDX(rd, rs1, rs2) __asm__ volatile(".insn r 0x0b, 0x4, 0x0, %0, %1, %2" : "=r"(rd) : "r"(rs1), "r"(rs2) : "memory")
#define SH1ADD(rd, rs1, rs2)  __asm__ volatile(".insn r 0x33, 0x2, 0x10, %0, %1, %2" : "=r"(rd) : "r"(rs1), "r"(rs2))
#define SH2ADD(rd, rs1, rs2)  __asm__ volatile(".insn r 0x33, 0x4, 0x10, %0, %1, %2" : "=r"(rd) : "r"(rs1), "r"(rs2))
#define SH3ADD(rd, rs1, rs2)  __asm__ volatile(".insn r 0x33, 0x6, 0x10, %0, %1, %2" : "=r"(rd) : "r"(rs1), "r"(rs2))

/* l*.idx with scale K: .insn r 0x0b, F3, K<<1 (funct7 = 0000 k1 k0 0) */
#define LIDX(F3, K, rd, rs1, rs2) __asm__ volatile(".insn r 0x0b, " #F3 ", " #K " << 1, %0, %1, %2" : "=r"(rd) : "r"(rs1), "r"(rs2) : "memory")
#define LIDX_ALLK(F3, out, rs1, rs2) do { LIDX(F3, 0, out[0], rs1, rs2); LIDX(F3, 1, out[1], rs1, rs2); \
                                          LIDX(F3, 2, out[2], rs1, rs2); LIDX(F3, 3, out[3], rs1, rs2); } while (0)

static int fails = 0, checks = 0;
#define CHECK(cond, ...) do { checks++; if (!(cond)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static int32_t words[16];
static uint8_t bytes[64];

int main(void) {
  for (int i = 0; i < 16; i++) words[i] = (int32_t)(0x80000000u + 0x11111111u * (uint32_t)i) ^ (i << 7);
  for (int i = 0; i < 64; i++) bytes[i] = (uint8_t)(0xF0 + i * 37);
  uintptr_t base = (uintptr_t)words, bbase = (uintptr_t)bytes;
  uint32_t r, a, b;

  /* lw.idx: rd fresh, rd = rs1, rd = rs2 */
  for (int i = 0; i < 16; i++) {
    a = base; b = 4u * (uint32_t)i;
    LW_IDX(r, a, b);         CHECK(r == (uint32_t)words[i], "lw.idx fresh i=%d got %08lx", i, (unsigned long)r);
    CHECK(a == base && b == 4u * (uint32_t)i, "lw.idx modified a source");
    a = base; b = 4u * (uint32_t)i; LW_IDX(a, a, b); CHECK(a == (uint32_t)words[i], "lw.idx rd=rs1 i=%d", i);
    a = base; b = 4u * (uint32_t)i; LW_IDX(b, a, b); CHECK(b == (uint32_t)words[i], "lw.idx rd=rs2 i=%d", i);
  }
  /* negative index: address add wraps modulo 2^32 */
  a = base + 64; b = (uint32_t)-64; LW_IDX(r, a, b); CHECK(r == (uint32_t)words[0], "lw.idx negative index");
  a = (uint32_t)-64; b = base + 64; LW_IDX(r, a, b); CHECK(r == (uint32_t)words[0], "lw.idx negative base");
  /* x0 as the index and as the base */
  a = base + 8; __asm__ volatile(".insn r 0x0b, 0x2, 0x0, %0, %1, x0" : "=r"(r) : "r"(a) : "memory"); CHECK(r == (uint32_t)words[2], "lw.idx rs2=x0");
  __asm__ volatile(".insn r 0x0b, 0x2, 0x0, %0, x0, %1" : "=r"(r) : "r"(a) : "memory"); CHECK(r == (uint32_t)words[2], "lw.idx rs1=x0");
  /* rs1 = rs2: address 2*rs1 */
  a = base / 2; if ((base & 1) == 0) { LW_IDX(r, a, a); CHECK(r == (uint32_t)words[0], "lw.idx rs1=rs2"); }
  /* sign extension: words[0] has bit 31 set */
  LW_IDX(r, base, 0u); CHECK((int32_t)r < 0, "lw.idx sign");

  /* lbu.idx: zero extension and all operand relationships */
  for (int i = 0; i < 64; i++) {
    a = bbase; b = (uint32_t)i; LBU_IDX(r, a, b); CHECK(r == bytes[i], "lbu.idx fresh i=%d got %lx", i, (unsigned long)r);
    CHECK(r < 256, "lbu.idx not zero-extended i=%d", i);
    a = bbase; b = (uint32_t)i; LBU_IDX(a, a, b); CHECK(a == bytes[i], "lbu.idx rd=rs1 i=%d", i);
    a = bbase; b = (uint32_t)i; LBU_IDX(b, a, b); CHECK(b == bytes[i], "lbu.idx rd=rs2 i=%d", i);
    a = (uint32_t)i; b = bbase; LBU_IDX(r, a, b); CHECK(r == bytes[i], "lbu.idx swapped i=%d", i);
  }
  a = bbase + 40; b = (uint32_t)-37; LBU_IDX(r, a, b); CHECK(r == bytes[3], "lbu.idx negative index");

  /* Zba shift-adds against the C expression, including rd = rs1, rd = rs2, rs1 = rs2 */
  static const uint32_t vals[] = {0, 1, 7, 0x12345678u, 0x7fffffffu, 0x80000000u, 0xffffffffu, 0xdeadbeefu};
  for (int i = 0; i < 8; i++) for (int j = 0; j < 8; j++) {
    uint32_t x = vals[i], y = vals[j];
    SH1ADD(r, x, y); CHECK(r == (x << 1) + y, "sh1add %lx %lx", (unsigned long)x, (unsigned long)y);
    SH2ADD(r, x, y); CHECK(r == (x << 2) + y, "sh2add %lx %lx", (unsigned long)x, (unsigned long)y);
    SH3ADD(r, x, y); CHECK(r == (x << 3) + y, "sh3add %lx %lx", (unsigned long)x, (unsigned long)y);
    a = x; b = y; SH2ADD(a, a, b); CHECK(a == (x << 2) + y, "sh2add rd=rs1");
    a = x; b = y; SH2ADD(b, a, b); CHECK(b == (x << 2) + y, "sh2add rd=rs2");
    a = x; SH2ADD(r, a, a); CHECK(r == (x << 2) + x, "sh2add rs1=rs2");
  }

  /* the rewriter's exact idioms, as a sanity check of the mapping tables in docs/isa_ext.md */
  for (int i = 0; i < 16; i++) {
    uint32_t idx = (uint32_t)i, p;
    SH2ADD(p, idx, base);                      /* slli idx,idx,2 ; add idx,idx,base */
    CHECK(p == base + 4u * (uint32_t)i, "index form");
    LW_IDX(r, base, 4u * (uint32_t)i);         /* add t,base,off ; lw t,0(t) */
    CHECK(r == (uint32_t)words[i], "indexed word");
  }
  /* A4: every width at every scale. Index i is scaled by 2^k; base chosen so (i << k) + base hits element i
     of an array whose element size is 2^k bytes (and also the plain byte offset), compared with C loads. */
  static union { uint8_t b[256]; uint16_t h[128]; uint32_t w[64]; } mem __attribute__((aligned(8)));
  for (int i = 0; i < 256; i++) mem.b[i] = (uint8_t)(0x81 + i * 53);
  uintptr_t m = (uintptr_t)&mem;
  for (uint32_t i = 0; i < 16; i++) {   /* keeps (2i << 3) inside the 256-byte array */
    uint32_t o[4];
    LIDX_ALLK(0x0, o, i, m);   /* lb  */
    for (int k = 0; k < 4; k++) CHECK(o[k] == (uint32_t)(int32_t)(int8_t)mem.b[i << k], "lb.idx k=%d i=%lu", k, (unsigned long)i);
    LIDX_ALLK(0x4, o, i, m);   /* lbu */
    for (int k = 0; k < 4; k++) CHECK(o[k] == mem.b[i << k], "lbu.idx k=%d i=%lu", k, (unsigned long)i);
    uint32_t ih = i * 2;       /* halfword offsets must stay aligned: scaled index 2i << k */
    LIDX_ALLK(0x1, o, ih, m);  /* lh  */
    for (int k = 0; k < 4; k++) CHECK(o[k] == (uint32_t)(int32_t)(int16_t)mem.h[(ih << k) / 2], "lh.idx k=%d i=%lu", k, (unsigned long)i);
    LIDX_ALLK(0x5, o, ih, m);  /* lhu */
    for (int k = 0; k < 4; k++) CHECK(o[k] == mem.h[(ih << k) / 2], "lhu.idx k=%d i=%lu", k, (unsigned long)i);
    uint32_t iw = i * 4;
    if ((iw << 3) < 256) { LIDX_ALLK(0x2, o, iw, m);   /* lw */
      for (int k = 0; k < 4; k++) CHECK(o[k] == mem.w[(iw << k) / 4], "lw.idx k=%d i=%lu", k, (unsigned long)i); }
    /* the natural use: element i of a 2^k-byte array with index i */
    LIDX(0x2, 2, o[0], i, m); if (i < 64) CHECK(o[0] == mem.w[i], "lw.idx.s2 element i=%lu", (unsigned long)i);
    LIDX(0x5, 1, o[1], i, m); CHECK(o[1] == mem.h[i], "lhu.idx.s1 element i=%lu", (unsigned long)i);
  }
  /* negative scaled index wraps; rd = rs1 and rd = rs2 */
  { uint32_t r2, a2 = (uint32_t)-3, b2 = m + 64; LIDX(0x2, 2, r2, a2, b2); CHECK(r2 == mem.w[13], "lw.idx.s2 negative index");
    a2 = 5; b2 = m; LIDX(0x2, 3, a2, a2, b2); CHECK(a2 == mem.w[10], "lw.idx.s3 rd=rs1");
    a2 = 5; b2 = m; LIDX(0x4, 1, b2, a2, b2); CHECK(b2 == mem.b[10], "lbu.idx.s1 rd=rs2"); }
  if (fails == 0) printf("PASS %d\n", checks); else printf("FAILED %d of %d\n", fails, checks);
  return fails != 0;
}
