/* gzip format via deflateInit2(windowBits 31): custom header (name, comment, extra field,
 * header crc), trailer crc32/isize against known constants, inflate with header auto-detect
 * (windowBits 47) and inflateGetHeader, a two-member stream decoded with inflateReset, and a
 * byte-at-a-time inflate with a tiny output buffer. */
#include "zcheck.h"
#define N 4096
#define TEXT_CRC 0xf15e5777UL
#define BIN_CRC  0x9b7a4d85UL
static unsigned char in[N], in2[N], comp[2 * (N + N / 8 + 256)], out[2 * N];

static unsigned long le32(const unsigned char *p) {
    return (unsigned long)p[0] | ((unsigned long)p[1] << 8) | ((unsigned long)p[2] << 16) | ((unsigned long)p[3] << 24);
}

static unsigned gz_member(unsigned char *dst, unsigned cap, const unsigned char *src, unsigned len, int level,
                          int with_header) {
    z_stream s; gz_header h; int err;
    static unsigned char extra[] = { 'R', 'V', 4, 0, 'i', 'm', 'c', '!' };
    memset(&s, 0, sizeof(s));
    CHECK_Z(deflateInit2(&s, level, Z_DEFLATED, 16 + MAX_WBITS, 9, Z_DEFAULT_STRATEGY), "deflateInit2 gzip");
    if (with_header) {
        memset(&h, 0, sizeof(h));
        h.text = 1; h.time = 0x5f000000UL; h.os = 3;
        h.extra = extra; h.extra_len = sizeof(extra);
        h.name = (Bytef *)"corpus.txt"; h.comment = (Bytef *)"rv32imc zlib corpus"; h.hcrc = 1;
        CHECK_Z(deflateSetHeader(&s, &h), "deflateSetHeader");
    }
    s.next_in = (z_const Bytef *)src; s.avail_in = len; s.next_out = dst; s.avail_out = cap;
    err = deflate(&s, Z_FINISH);
    CHECK(err == Z_STREAM_END, "gzip deflate %d", err);
    CHECK_Z(deflateEnd(&s), "deflateEnd");
    return (unsigned)s.total_out;
}

int main(void) {
    z_stream s; gz_header h; int err;
    unsigned len1, len2, i;
    unsigned char name[32], comment[32], extra[16];

    gen_text(in, N, 1); gen_binary(in2, N, 2);
    len1 = gz_member(comp, sizeof(comp), in, N, 6, 1);
    CHECK(comp[0] == 0x1f && comp[1] == 0x8b && comp[2] == 8, "gzip magic");
    CHECK(comp[3] == (2 | 4 | 8 | 16 | 1), "gzip flags %02x", comp[3]);   /* FHCRC FEXTRA FNAME FCOMMENT FTEXT */
    CHECK(le32(comp + len1 - 8) == TEXT_CRC, "gzip trailer crc %08lx", le32(comp + len1 - 8));
    CHECK(le32(comp + len1 - 4) == N, "gzip trailer isize");
    len2 = gz_member(comp + len1, sizeof(comp) - len1, in2, N, 9, 0);
    CHECK(le32(comp + len1 + len2 - 8) == BIN_CRC, "member 2 trailer crc");
    printf("gzip members: %u + %u bytes\n", len1, len2);

    /* auto-detect inflate of member 1 with header extraction */
    memset(&s, 0, sizeof(s)); memset(&h, 0, sizeof(h));
    CHECK_Z(inflateInit2(&s, 32 + MAX_WBITS), "inflateInit2 auto");
    h.name = name; h.name_max = sizeof(name); h.comment = comment; h.comm_max = sizeof(comment);
    h.extra = extra; h.extra_max = sizeof(extra);
    CHECK_Z(inflateGetHeader(&s, &h), "inflateGetHeader");
    s.next_in = comp; s.avail_in = len1 + len2; s.next_out = out; s.avail_out = sizeof(out);
    err = inflate(&s, Z_NO_FLUSH);
    CHECK(err == Z_STREAM_END, "member 1 inflate %d", err);
    CHECK(h.done == 1 && h.text == 1 && h.os == 3 && h.time == 0x5f000000UL && h.hcrc == 1, "header fields");
    CHECK(strcmp((char *)name, "corpus.txt") == 0 && strcmp((char *)comment, "rv32imc zlib corpus") == 0, "header strings");
    CHECK(h.extra_len == 8 && memcmp(extra, "RV\4\0imc!", 8) == 0, "header extra");
    CHECK(s.total_out == N && memcmp(out, in, N) == 0 && s.adler == TEXT_CRC, "member 1 data");
    CHECK(s.avail_in == len2, "member 1 consumed %u", len1 + len2 - s.avail_in);
    /* second member: reset and continue on the remaining input */
    CHECK_Z(inflateReset(&s), "inflateReset");
    s.next_out = out + N; s.avail_out = N;
    err = inflate(&s, Z_FINISH);
    CHECK(err == Z_STREAM_END && s.total_out == N && memcmp(out + N, in2, N) == 0, "member 2 data");
    CHECK(s.adler == BIN_CRC, "member 2 crc");
    inflateEnd(&s);

    /* byte-at-a-time input, 61-byte output window, explicit gzip-only windowBits */
    memset(&s, 0, sizeof(s)); memset(out, 0, N);
    CHECK_Z(inflateInit2(&s, 16 + MAX_WBITS), "inflateInit2 gzip");
    s.next_in = comp; s.next_out = out; i = 0;
    do {
        s.avail_in = 1;
        s.avail_out = (unsigned)(out + N - s.next_out) < 61 ? (unsigned)(out + N - s.next_out) : 61;
        err = inflate(&s, Z_NO_FLUSH);
        CHECK(err == Z_OK || err == Z_STREAM_END || err == Z_BUF_ERROR, "trickle inflate %d", err);
        i++;
    } while (err != Z_STREAM_END);
    CHECK(err == Z_STREAM_END && s.total_out == N && memcmp(out, in, N) == 0, "trickle data");
    CHECK((unsigned)s.total_in == len1, "trickle consumed %lu", s.total_in);
    inflateEnd(&s);

    /* a corrupted trailer must be detected */
    comp[len1 - 6] ^= 0x40;
    len2 = N;
    CHECK(zc_inflate(out, &len2, comp, len1, 16 + MAX_WBITS) == Z_DATA_ERROR, "bad crc not detected");
    printf("zl_gzip OK (%u inflate calls)\n", i);
    return 0;
}
