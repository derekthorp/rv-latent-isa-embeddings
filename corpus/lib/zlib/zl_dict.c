/* Preset dictionaries and stream utilities: zlib-wrapped deflate with deflateSetDictionary,
 * inflate stopping at Z_NEED_DICT with the dictionary id equal to adler32(dict), raw deflate
 * with a dictionary, deflateGetDictionary, deflateCopy / inflateCopy forking a stream midway,
 * deflateBound / deflateTune, compress2 / uncompress2, and inflateSync recovering after a
 * corrupted region at a full-flush point. */
#include "zcheck.h"
#define N 4096
static unsigned char in[N], dict[1024], comp[N + N / 4 + 256], comp2[N + N / 4 + 256], out[N];

static void with_dict(int wbits, unsigned *clen_out) {
    z_stream d, i; int err; unsigned clen; unsigned char got[1024]; uInt glen = sizeof(got);
    unsigned long dictid = adler32(1L, dict, sizeof(dict));
    memset(&d, 0, sizeof(d));
    CHECK_Z(deflateInit2(&d, 9, Z_DEFLATED, wbits, 9, Z_DEFAULT_STRATEGY), "deflateInit2");
    CHECK_Z(deflateSetDictionary(&d, dict, sizeof(dict)), "deflateSetDictionary");
    CHECK_Z(deflateGetDictionary(&d, got, &glen), "deflateGetDictionary");
    CHECK(glen == sizeof(dict) && memcmp(got, dict, glen) == 0, "dictionary readback");
    if (wbits > 0) CHECK(d.adler == dictid, "deflate dictid");
    d.next_in = in; d.avail_in = N; d.next_out = comp; d.avail_out = sizeof(comp);
    CHECK(deflate(&d, Z_FINISH) == Z_STREAM_END, "dict deflate");
    clen = (unsigned)d.total_out; deflateEnd(&d);

    memset(&i, 0, sizeof(i)); memset(out, 0, N);
    CHECK_Z(inflateInit2(&i, wbits), "inflateInit2");
    i.next_in = comp; i.avail_in = clen; i.next_out = out; i.avail_out = N;
    if (wbits > 0) {
        err = inflate(&i, Z_NO_FLUSH);
        CHECK(err == Z_NEED_DICT && i.adler == dictid, "expected Z_NEED_DICT, got %d", err);
    }
    CHECK_Z(inflateSetDictionary(&i, dict, sizeof(dict)), "inflateSetDictionary");
    err = inflate(&i, Z_FINISH);
    CHECK(err == Z_STREAM_END && i.total_out == N && memcmp(in, out, N) == 0, "dict inflate %d", err);
    inflateEnd(&i);
    *clen_out = clen;
}

int main(void) {
    z_stream d, d2, i, i2; int err; unsigned clen, clen2, half = N / 2;
    uLongf dl; uLong sl;

    gen_text(in, N, 7);
    gen_text(dict, sizeof(dict), 8);
    with_dict(MAX_WBITS, &clen);  printf("zlib + dictionary: %u\n", clen);
    with_dict(-MAX_WBITS, &clen); printf("raw + dictionary: %u\n", clen);
    clen = sizeof(comp);
    CHECK_Z(zc_deflate(comp, &clen, in, N, 9, MAX_WBITS, 9, Z_DEFAULT_STRATEGY), "deflate");
    printf("no dictionary: %u\n", clen);

    /* deflateCopy: compress the first half, fork, finish both copies with different params */
    memset(&d, 0, sizeof(d)); memset(&d2, 0, sizeof(d2));
    CHECK_Z(deflateInit(&d, 6), "deflateInit");
    CHECK_Z(deflateTune(&d, 16, 64, 128, 256), "deflateTune");
    CHECK(deflateBound(&d, N) >= N, "deflateBound");
    d.next_in = in; d.avail_in = half; d.next_out = comp; d.avail_out = sizeof(comp);
    CHECK(deflate(&d, Z_NO_FLUSH) == Z_OK, "first half");
    CHECK_Z(deflateCopy(&d2, &d), "deflateCopy");
    d.avail_in = N - half; CHECK(deflate(&d, Z_FINISH) == Z_STREAM_END, "finish original");
    clen = (unsigned)d.total_out;
    memcpy(comp2, comp, (size_t)(d2.next_out - comp));
    d2.next_out = comp2 + (d2.next_out - comp); d2.avail_out = sizeof(comp2) - (unsigned)d2.total_out;
    CHECK_Z(deflateParams(&d2, 1, Z_FILTERED), "deflateParams on copy");
    d2.avail_in = N - half; CHECK(deflate(&d2, Z_FINISH) == Z_STREAM_END, "finish copy");
    clen2 = (unsigned)d2.total_out;
    deflateEnd(&d); deflateEnd(&d2);
    dl = N; sl = clen;
    CHECK(uncompress2(out, &dl, comp, &sl) == Z_OK && dl == N && sl == clen && memcmp(in, out, N) == 0, "original stream");
    dl = N; memset(out, 0, N);
    CHECK(uncompress(out, &dl, comp2, clen2) == Z_OK && dl == N && memcmp(in, out, N) == 0, "copied stream");
    printf("deflateCopy: %u / %u\n", clen, clen2);

    /* inflateCopy: inflate part way, fork, both finish identically */
    memset(&i, 0, sizeof(i)); memset(&i2, 0, sizeof(i2)); memset(out, 0, N);
    CHECK_Z(inflateInit(&i), "inflateInit");
    i.next_in = comp; i.avail_in = clen / 3; i.next_out = out; i.avail_out = N;
    CHECK(inflate(&i, Z_NO_FLUSH) == Z_OK, "partial inflate");
    CHECK_Z(inflateCopy(&i2, &i), "inflateCopy");
    i.avail_in = clen - clen / 3; CHECK(inflate(&i, Z_FINISH) == Z_STREAM_END, "finish original inflate");
    CHECK(memcmp(in, out, N) == 0, "original inflate data");
    memset(out + i2.total_out, 0, N - i2.total_out);
    i2.avail_in = clen - clen / 3; CHECK(inflate(&i2, Z_FINISH) == Z_STREAM_END, "finish copied inflate");
    CHECK(i2.total_out == N && memcmp(in, out, N) == 0, "copied inflate data");
    inflateEnd(&i); inflateEnd(&i2);

    /* compress2 / uncompress round trip at level 3 */
    dl = sizeof(comp);
    CHECK(compress2(comp, &dl, in, N, 3) == Z_OK, "compress2");
    sl = N; memset(out, 0, N);
    CHECK(uncompress(out, &sl, comp, dl) == Z_OK && sl == N && memcmp(in, out, N) == 0, "uncompress");

    /* inflateSync: full flush in the middle, corrupt the first part, resync and recover the rest */
    memset(&d, 0, sizeof(d));
    CHECK_Z(deflateInit2(&d, 6, Z_DEFLATED, -MAX_WBITS, 8, Z_DEFAULT_STRATEGY), "deflateInit2 raw");
    d.next_in = in; d.avail_in = half; d.next_out = comp; d.avail_out = sizeof(comp);
    CHECK(deflate(&d, Z_FULL_FLUSH) == Z_OK, "full flush");
    unsigned flushpos = (unsigned)d.total_out;
    d.avail_in = N - half; CHECK(deflate(&d, Z_FINISH) == Z_STREAM_END, "finish sync stream");
    clen = (unsigned)d.total_out; deflateEnd(&d);
    memset(comp + 2, 0x55, 40);          /* garbage in the first half */
    memset(&i, 0, sizeof(i)); memset(out, 0, N);
    CHECK_Z(inflateInit2(&i, -MAX_WBITS), "inflateInit2 raw");
    i.next_in = comp; i.avail_in = clen; i.next_out = out; i.avail_out = N;
    err = inflate(&i, Z_SYNC_FLUSH);
    CHECK(err == Z_DATA_ERROR || err == Z_OK || err == Z_BUF_ERROR, "corrupt inflate %d", err);
    i.next_in = comp + 50; i.avail_in = clen - 50;   /* skip past the damage */
    CHECK_Z(inflateSync(&i), "inflateSync");
    CHECK((unsigned)(i.next_in - comp) == flushpos, "synced at %u, flush at %u", (unsigned)(i.next_in - comp), flushpos);
    i.next_out = out; i.avail_out = N;
    err = inflate(&i, Z_FINISH);
    CHECK(err == Z_STREAM_END && i.next_out - out == (long)(N - half) && memcmp(out, in + half, N - half) == 0,
          "recovered data %d", err);
    inflateEnd(&i);
    printf("zl_dict OK\n");
    return 0;
}
