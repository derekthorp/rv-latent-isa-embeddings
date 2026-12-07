/* Shared helpers for the zlib corpus harnesses: deterministic input generators and a CHECK
 * macro that exits non-zero with a message, so Spike's exit code is the verdict. */
#ifndef ZCHECK_H
#define ZCHECK_H
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "zlib.h"

#define CHECK(cond, ...) do { if (!(cond)) { printf("FAIL %s:%d: ", __FILE__, __LINE__); \
    printf(__VA_ARGS__); printf("\n"); exit(1); } } while (0)
#define CHECK_Z(err, what) CHECK((err) == Z_OK, "%s returned %d", what, (int)(err))

static unsigned long zc_seed;
static unsigned zc_rand(void) {           /* 32-bit LCG (Numerical Recipes), top bits used */
    zc_seed = (zc_seed * 1664525UL + 1013904223UL) & 0xffffffffUL;
    return (unsigned)(zc_seed >> 8);
}

/* English-like text: words drawn from a fixed list, with punctuation and line breaks. */
static void gen_text(unsigned char *buf, unsigned len, unsigned long seed) {
    static const char *words[] = {
        "the", "of", "and", "to", "in", "is", "that", "for", "it", "as", "with", "was",
        "compression", "window", "literal", "length", "distance", "huffman", "tree", "block",
        "stream", "buffer", "match", "lazy", "hash", "chain", "deflate", "inflate", "zlib",
        "instruction", "register", "pipeline", "decoder", "fusion", "latency", "a", "on", "by"
    };
    unsigned n = sizeof(words) / sizeof(words[0]), i = 0, col = 0;
    zc_seed = seed;
    while (i < len) {
        const char *w = words[zc_rand() % n];
        while (*w && i < len) { buf[i++] = (unsigned char)*w++; col++; }
        if (i >= len) break;
        unsigned r = zc_rand() % 16;
        if (r == 0 && i + 1 < len) { buf[i++] = '.'; buf[i++] = ' '; col += 2; }
        else if (r == 1) { buf[i++] = ','; col++; }
        else if (col > 64) { buf[i++] = '\n'; col = 0; }
        else { buf[i++] = ' '; col++; }
    }
}

/* Binary data: little-endian 16-bit samples of a slow triangle wave plus noise, interleaved
 * with a table of incrementing 32-bit records, and a stretch of pure noise. */
static void gen_binary(unsigned char *buf, unsigned len, unsigned long seed) {
    unsigned i = 0, t = 0;
    zc_seed = seed;
    while (i < len) {
        unsigned phase = (i / 1024) % 3;
        if (phase == 0) {
            int tri = (int)(t % 512); if (tri > 255) tri = 511 - tri;
            int s = tri * 64 + (int)(zc_rand() % 32) - 16; t += 3;
            buf[i++] = (unsigned char)(s & 0xff); if (i < len) buf[i++] = (unsigned char)((s >> 8) & 0xff);
        } else if (phase == 1) {
            unsigned rec = 0x10000u + i / 8;
            unsigned k;
            for (k = 0; k < 4 && i < len; k++) buf[i++] = (unsigned char)(rec >> (8 * k));
            for (k = 0; k < 4 && i < len; k++) buf[i++] = (unsigned char)(zc_rand() % 4);
        } else {
            buf[i++] = (unsigned char)zc_rand();
        }
    }
}

/* One-shot deflate of src with the given parameters into dst (*dlen in: capacity, out: size). */
static int zc_deflate(unsigned char *dst, unsigned *dlen, const unsigned char *src, unsigned slen,
                      int level, int wbits, int memlevel, int strategy) {
    z_stream s; int err;
    memset(&s, 0, sizeof(s));
    err = deflateInit2(&s, level, Z_DEFLATED, wbits, memlevel, strategy);
    if (err != Z_OK) return err;
    s.next_in = (z_const Bytef *)src; s.avail_in = slen;
    s.next_out = dst; s.avail_out = *dlen;
    err = deflate(&s, Z_FINISH);
    *dlen = (unsigned)s.total_out;
    deflateEnd(&s);
    return err == Z_STREAM_END ? Z_OK : (err == Z_OK ? Z_BUF_ERROR : err);
}

/* One-shot inflate; returns Z_OK only on Z_STREAM_END. */
static int zc_inflate(unsigned char *dst, unsigned *dlen, const unsigned char *src, unsigned slen,
                      int wbits) {
    z_stream s; int err;
    memset(&s, 0, sizeof(s));
    err = inflateInit2(&s, wbits);
    if (err != Z_OK) return err;
    s.next_in = (z_const Bytef *)src; s.avail_in = slen;
    s.next_out = dst; s.avail_out = *dlen;
    err = inflate(&s, Z_FINISH);
    *dlen = (unsigned)s.total_out;
    inflateEnd(&s);
    return err == Z_STREAM_END ? Z_OK : (err == Z_OK ? Z_BUF_ERROR : err);
}
#endif
