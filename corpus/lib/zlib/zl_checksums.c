/* crc32 / adler32 against published and precomputed constants: whole buffers, byte-at-a-time,
 * odd lengths at every alignment, and the *_combine functions stitching split buffers. */
#include "zcheck.h"
#define N 4096
#define TEXT_CRC   0xf15e5777UL
#define TEXT_ADLER 0xe2c9de75UL
#define BIN_CRC    0x9b7a4d85UL
#define BIN_ADLER  0x8f88cf45UL
static unsigned char buf[N + 8];

static void check_buffer(const char *name, const unsigned char *p, unsigned long crc_expect,
                         unsigned long adler_expect) {
    unsigned long c, a; unsigned i, split, off;
    c = crc32(0L, p, N); a = adler32(1L, p, N);
    CHECK(c == crc_expect, "%s crc32 %08lx", name, c);
    CHECK(a == adler_expect, "%s adler32 %08lx", name, a);
    CHECK(crc32_z(0L, p, (z_size_t)N) == crc_expect, "%s crc32_z", name);
    CHECK(adler32_z(1L, p, (z_size_t)N) == adler_expect, "%s adler32_z", name);
    /* byte at a time over the first 2 KB, then the rest in one call */
    c = crc32(0L, Z_NULL, 0); a = adler32(0L, Z_NULL, 0);
    for (i = 0; i < 2048; i++) { c = crc32(c, p + i, 1); a = adler32(a, p + i, 1); }
    c = crc32(c, p + i, N - i); a = adler32(a, p + i, N - i);
    CHECK(c == crc_expect && a == adler_expect, "%s bytewise", name);
    /* ragged chunks: 1, 2, 3, ... 63 bytes */
    c = 0; a = 1; off = 0;
    for (i = 1; off < N; i = i % 63 + 1) {
        unsigned n = N - off < i ? N - off : i;
        c = crc32(c, p + off, n); a = adler32(a, p + off, n); off += n;
    }
    CHECK(c == crc_expect && a == adler_expect, "%s ragged", name);
    /* combine at several split points */
    for (split = 1; split < N; split = split * 3 + 7) {
        unsigned long c1 = crc32(0L, p, split), c2 = crc32(0L, p + split, N - split);
        unsigned long a1 = adler32(1L, p, split), a2 = adler32(1L, p + split, N - split);
        CHECK(crc32_combine(c1, c2, (z_off_t)(N - split)) == crc_expect, "%s crc32_combine at %u", name, split);
        CHECK(adler32_combine(a1, a2, (z_off_t)(N - split)) == adler_expect, "%s adler32_combine at %u", name, split);
        CHECK(crc32_combine_op(c1, c2, crc32_combine_gen((z_off_t)(N - split))) == crc_expect, "%s combine_op", name);
    }
}

int main(void) {
    static const unsigned char check[] = "123456789";
    static const unsigned char wiki[] = "Wikipedia";
    unsigned align, len;
    CHECK(crc32(0L, check, 9) == 0xcbf43926UL, "crc32 check value");
    CHECK(adler32(1L, check, 9) == 0x091e01deUL, "adler32 check value");
    CHECK(adler32(1L, wiki, 9) == 0x11e60398UL, "adler32 Wikipedia");
    CHECK(crc32(0L, Z_NULL, 0) == 0 && adler32(0L, Z_NULL, 0) == 1, "initial values");
    gen_text(buf, N, 1);   check_buffer("text", buf, TEXT_CRC, TEXT_ADLER);
    /* unaligned starts: shift the text by 1..7 bytes, results must not change */
    for (align = 1; align < 8; align++) {
        memmove(buf + align, buf + align - 1, N);
        CHECK(crc32(0L, buf + align, N) == TEXT_CRC, "crc32 at alignment %u", align);
        CHECK(adler32(1L, buf + align, N) == TEXT_ADLER, "adler32 at alignment %u", align);
    }
    /* every short length from an odd address agrees with bytewise evaluation */
    for (len = 0; len < 100; len++) {
        unsigned long c = 0, a = 1; unsigned i;
        for (i = 0; i < len; i++) { c = crc32(c, buf + 3 + i, 1); a = adler32(a, buf + 3 + i, 1); }
        CHECK(crc32(0L, buf + 3, len) == c && adler32(1L, buf + 3, len) == a, "short length %u", len);
    }
    gen_binary(buf, N, 2); check_buffer("binary", buf, BIN_CRC, BIN_ADLER);
    printf("zl_checksums OK\n");
    return 0;
}
