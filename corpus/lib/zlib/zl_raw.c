/* Raw deflate (negative windowBits): window sizes 2^9..2^15 with memLevel 1..8, every strategy
 * (filtered, huffman-only, RLE, fixed), inflate with the matching small window; then one stream
 * that changes level/strategy mid-way with deflateParams and mixes Z_SYNC_FLUSH, Z_FULL_FLUSH,
 * Z_PARTIAL_FLUSH and Z_BLOCK, plus deflatePrime/inflatePrime bits ahead of the data. */
#include "zcheck.h"
#define N 4096
static unsigned char in[N], comp[N + N / 4 + 512], out[N];

static void roundtrip(const char *name, int level, int wbits, int memlevel, int strategy) {
    unsigned clen = sizeof(comp), olen = N;
    unsigned long c = crc32(0L, in, N);
    CHECK_Z(zc_deflate(comp, &clen, in, N, level, wbits, memlevel, strategy), "raw deflate");
    CHECK_Z(zc_inflate(out, &olen, comp, clen, wbits), "raw inflate");
    CHECK(olen == N && crc32(0L, out, N) == c && memcmp(in, out, N) == 0,
          "%s level %d wbits %d mem %d strat %d", name, level, wbits, memlevel, strategy);
    printf("%s L%d w%d m%d s%d: %u\n", name, level, wbits, memlevel, strategy, clen);
}

static void mixed_stream(void) {
    static const struct { int level, strategy, flush; unsigned len; } seg[] = {
        { 6, Z_DEFAULT_STRATEGY, Z_NO_FLUSH, 700 },    { 1, Z_DEFAULT_STRATEGY, Z_SYNC_FLUSH, 500 },
        { 9, Z_FILTERED, Z_PARTIAL_FLUSH, 800 },      { 2, Z_HUFFMAN_ONLY, Z_FULL_FLUSH, 300 },
        { 4, Z_RLE, Z_BLOCK, 600 },                    { 0, Z_DEFAULT_STRATEGY, Z_SYNC_FLUSH, 200 },
        { 7, Z_FIXED, Z_NO_FLUSH, 500 },               { 5, Z_DEFAULT_STRATEGY, Z_FINISH, 496 },
    };
    z_stream s; unsigned i, off = 0, pending; int bits, err;
    memset(&s, 0, sizeof(s));
    CHECK_Z(deflateInit2(&s, 6, Z_DEFLATED, -MAX_WBITS, 8, Z_DEFAULT_STRATEGY), "deflateInit2 raw");
    CHECK_Z(deflatePrime(&s, 5, 0x15), "deflatePrime");
    s.next_out = comp; s.avail_out = sizeof(comp);
    for (i = 0; i < sizeof(seg) / sizeof(seg[0]); i++) {
        CHECK_Z(deflateParams(&s, seg[i].level, seg[i].strategy), "deflateParams");
        s.next_in = in + off; s.avail_in = seg[i].len; off += seg[i].len;
        err = deflate(&s, seg[i].flush);
        CHECK(err == (seg[i].flush == Z_FINISH ? Z_STREAM_END : Z_OK), "segment %u deflate %d", i, err);
        CHECK(s.avail_in == 0, "segment %u input left", i);
        if (seg[i].flush == Z_SYNC_FLUSH || seg[i].flush == Z_FULL_FLUSH)
            CHECK(s.next_out[-1] == 0xff && s.next_out[-2] == 0xff, "segment %u flush marker", i);
        CHECK_Z(deflatePending(&s, &pending, &bits), "deflatePending");
    }
    CHECK(off == N, "segments cover %u", off);
    unsigned clen = (unsigned)s.total_out;
    CHECK_Z(deflateEnd(&s), "deflateEnd");

    memset(&s, 0, sizeof(s)); memset(out, 0, N);
    CHECK_Z(inflateInit2(&s, -MAX_WBITS), "inflateInit2 raw");
    /* the primed 5 bits sit in front of the first block header: feed them back the same way */
    s.next_in = comp; s.avail_in = 1;
    s.next_out = out; s.avail_out = N;
    {   /* consume the first byte manually: low 5 bits were primed, high 3 bits start block 1 */
        unsigned char b = comp[0];
        CHECK((b & 0x1f) == 0x15, "primed bits %02x", b);
        s.next_in = comp + 1; s.avail_in = clen - 1;
        CHECK_Z(inflatePrime(&s, 3, b >> 5), "inflatePrime");
    }
    err = inflate(&s, Z_FINISH);
    CHECK(err == Z_STREAM_END && s.total_out == N && memcmp(out, in, N) == 0, "mixed stream inflate %d", err);
    inflateEnd(&s);
    printf("mixed stream: %u -> %u\n", N, clen);
}

int main(void) {
    static const int strategies[] = { Z_DEFAULT_STRATEGY, Z_FILTERED, Z_HUFFMAN_ONLY, Z_RLE, Z_FIXED };
    unsigned i;
    gen_text(in, N, 3);
    for (i = 2; i < 5; i++) roundtrip("text", i == 4 ? 2 : 5, -MAX_WBITS, 8, strategies[i]);
    roundtrip("text", 6, -9, 1, Z_DEFAULT_STRATEGY);
    roundtrip("text", 9, -10, 2, Z_FILTERED);
    gen_binary(in, N, 4);
    roundtrip("binary", 4, -11, 3, Z_RLE);
    gen_text(in, N, 5);
    mixed_stream();
    printf("zl_raw OK\n");
    return 0;
}
