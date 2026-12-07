/* deflate (zlib wrapper) at levels 0, 1, 6, 9 on 4 KB of text and 4 KB of binary data,
 * one-shot, and streamed (text) in 1 KB input / 512 B output chunks at level 6; every stream must inflate back to the input, and the
 * adler32 trailer must equal the known constant for the input. One-shot output must also be
 * byte-identical to a reference zlib (host zlib 1.2.12, Python zlib.compress): same length and
 * same crc32 of the compressed bytes. */
#include "zcheck.h"
#define N 4096
#define TEXT_ADLER 0xe2c9de75UL
#define BIN_ADLER  0x8f88cf45UL
static unsigned char in[N], comp[N + N / 8 + 64], out[N];

static void stream_deflate(const unsigned char *src, unsigned *clen, int level) {
    z_stream s; int err, flush; unsigned off = 0;
    memset(&s, 0, sizeof(s));
    CHECK_Z(deflateInit(&s, level), "deflateInit");
    s.next_out = comp;
    do {
        unsigned chunk = N - off < 1024 ? N - off : 1024;
        s.next_in = (z_const Bytef *)(src + off); s.avail_in = chunk; off += chunk;
        flush = off == N ? Z_FINISH : Z_NO_FLUSH;
        do {
            unsigned room = (unsigned)(comp + sizeof(comp) - s.next_out);
            s.avail_out = room < 512 ? room : 512;
            err = deflate(&s, flush);
            CHECK(err != Z_STREAM_ERROR, "deflate stream error");
        } while (s.avail_out == 0);
        CHECK(s.avail_in == 0, "input left over");
    } while (flush != Z_FINISH);
    CHECK(err == Z_STREAM_END, "deflate did not end: %d", err);
    *clen = (unsigned)s.total_out;
    CHECK_Z(deflateEnd(&s), "deflateEnd");
}

static void stream_inflate(unsigned clen) {
    z_stream s; int err; unsigned off = 0;
    memset(&s, 0, sizeof(s));
    CHECK_Z(inflateInit(&s), "inflateInit");
    s.next_out = out; s.avail_out = sizeof(out);
    do {
        unsigned chunk = clen - off < 777 ? clen - off : 777;
        s.next_in = comp + off; s.avail_in = chunk; off += chunk;
        err = inflate(&s, Z_NO_FLUSH);
        CHECK(err == Z_OK || err == Z_STREAM_END, "inflate error %d", err);
    } while (err != Z_STREAM_END && off < clen);
    CHECK(err == Z_STREAM_END, "inflate did not end");
    CHECK(s.total_out == N, "inflated %lu bytes", s.total_out);
    CHECK(s.adler == adler32(1L, in, N), "stream adler");
    inflateEnd(&s);
}

/* reference (length, crc32 of compressed stream) per level, levels as in run() */
static const unsigned long text_ref[4][2] = { {4107, 0x8ef6cac5UL}, {1359, 0xbd3b2630UL},
    {1232, 0x0e227c97UL}, {1232, 0xecebe05bUL} };
static const unsigned long bin_ref[4][2] = { {4107, 0x22b3803aUL}, {3638, 0x03ad65f5UL},
    {3599, 0x795786c5UL}, {3599, 0xb3b646baUL} };

static void run(const char *name, unsigned long adler_expect, const unsigned long ref[4][2]) {
    static const int levels[] = { 0, 1, 6, 9 };
    unsigned i, clen, olen;
    unsigned long a = adler32(0L, Z_NULL, 0);
    a = adler32(a, in, N);
    CHECK(a == adler_expect, "%s adler32 %08lx", name, a);
    for (i = 0; i < sizeof(levels) / sizeof(levels[0]); i++) {
        int lv = levels[i];
        clen = sizeof(comp);
        CHECK_Z(zc_deflate(comp, &clen, in, N, lv, MAX_WBITS, 8, Z_DEFAULT_STRATEGY), "deflate");
        unsigned long tr = ((unsigned long)comp[clen - 4] << 24) | ((unsigned long)comp[clen - 3] << 16) |
                           ((unsigned long)comp[clen - 2] << 8) | comp[clen - 1];
        CHECK(tr == adler_expect, "%s level %d trailer %08lx", name, lv, tr);
        CHECK(clen <= compressBound(N), "bound");
        CHECK(clen == ref[i][0] && crc32(0L, comp, clen) == ref[i][1],
              "%s level %d output differs from reference (len %u)", name, lv, clen);
        if (lv > 0) CHECK(clen < N, "%s level %d did not compress (%u)", name, lv, clen);
        memset(out, 0, N); olen = N;
        CHECK_Z(zc_inflate(out, &olen, comp, clen, MAX_WBITS), "inflate");
        CHECK(olen == N && memcmp(in, out, N) == 0, "%s level %d round trip", name, lv);
        printf("%s level %d: %u -> %u\n", name, lv, N, clen);
        if (lv == 6 && adler_expect == TEXT_ADLER) {
            stream_deflate(in, &clen, lv);
            memset(out, 0, N);
            stream_inflate(clen);
            CHECK(memcmp(in, out, N) == 0, "%s level %d streamed round trip", name, lv);
            printf("%s level %d streamed: %u -> %u\n", name, lv, N, clen);
        }
    }
}

int main(void) {
    gen_text(in, N, 1);   run("text", TEXT_ADLER, text_ref);
    gen_binary(in, N, 2); run("binary", BIN_ADLER, bin_ref);
    printf("zl_levels OK\n");
    return 0;
}
