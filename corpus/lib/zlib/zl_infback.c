/* inflateBack (callback-driven raw inflate with a caller-owned 32 KB window) on raw deflate
 * streams of 4 KB text and binary data at levels 1/9 and with Z_FIXED, input delivered in 97-byte
 * pieces, output checked by crc32 and memcmp; also a truncated stream must fail cleanly. */
#include "zcheck.h"
#define N 4096
#define TEXT_CRC 0xf15e5777UL
#define BIN_CRC  0x9b7a4d85UL
static unsigned char in[N], comp[N + N / 8 + 64], out[N];
static unsigned char window[1U << MAX_WBITS];

struct src { const unsigned char *p; unsigned left; };
struct dst { unsigned char *p; unsigned used; unsigned long crc; };

static unsigned pull(void *d, z_const unsigned char **buf) {
    struct src *s = (struct src *)d; unsigned n = s->left < 97 ? s->left : 97;
    *buf = (z_const unsigned char *)s->p; s->p += n; s->left -= n;
    return n;
}
static int push(void *d, unsigned char *buf, unsigned len) {
    struct dst *o = (struct dst *)d;
    if (o->used + len > N) return 1;
    memcpy(o->p + o->used, buf, len); o->used += len;
    o->crc = crc32(o->crc, buf, len);
    return 0;
}

static int back(unsigned clen, struct dst *o) {
    z_stream s; struct src i = { comp, clen }; int err;
    memset(&s, 0, sizeof(s));
    CHECK_Z(inflateBackInit(&s, MAX_WBITS, window), "inflateBackInit");
    o->p = out; o->used = 0; o->crc = crc32(0L, Z_NULL, 0);
    err = inflateBack(&s, pull, &i, push, o);
    inflateBackEnd(&s);
    return err;
}

static void run(const char *name, unsigned long crc_expect) {
    static const struct { int level, strategy; } cfg[] = {
        { 1, Z_DEFAULT_STRATEGY }, { 9, Z_DEFAULT_STRATEGY }, { 6, Z_FIXED } };
    unsigned k, clen; struct dst o;
    CHECK(crc32(0L, in, N) == crc_expect, "%s crc32", name);
    for (k = 0; k < 3; k++) {
        clen = sizeof(comp);
        CHECK_Z(zc_deflate(comp, &clen, in, N, cfg[k].level, -MAX_WBITS, 8, cfg[k].strategy), "raw deflate");
        memset(out, 0, N);
        CHECK(back(clen, &o) == Z_STREAM_END, "%s inflateBack", name);
        CHECK(o.used == N && o.crc == crc_expect && memcmp(out, in, N) == 0, "%s cfg %u output", name, k);
        printf("%s level %d strategy %d: %u bytes, inflateBack ok\n", name, cfg[k].level, cfg[k].strategy, clen);
    }
    /* truncated input: inflateBack must report Z_BUF_ERROR, not succeed */
    CHECK(back(clen / 2, &o) == Z_BUF_ERROR, "%s truncated stream", name);
}

int main(void) {
    gen_text(in, N, 1);   run("text", TEXT_CRC);
    gen_binary(in, N, 2); run("binary", BIN_CRC);
    printf("zl_infback OK\n");
    return 0;
}
