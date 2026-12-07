/* Hash known-answer tests through the library's per-algorithm APIs (the upstream
 * self tests for these hash a million bytes each, too long for the corpus):
 *   SHA2 build (-DKAT_SHA2): SHA-1/224/256/384/512 on "", "abc", 1000 bytes one-shot and
 *     4000 bytes fed in uneven multi-part chunks; HMAC-SHA-1/256/512 via mbedtls_md_hmac
 *     (short key and a key longer than the block); PBKDF2-HMAC (RFC 6070 #2, SHA-256 c=200).
 *   SHA3 build (-DKAT_SHA3): SHA3-224/256/384/512 on the same shapes (1500-byte multi-part),
 *     SHAKE128/256 with 64-byte output.
 * Expected values come from Python hashlib (gen_kat.py -> kat_expected.h). */
#define MBEDTLS_DECLARE_PRIVATE_IDENTIFIERS
#include "mbedtls/build_info.h"
#include "mbedtls/md.h"
#include "mbedtls/private/sha1.h"
#include "mbedtls/private/sha256.h"
#include "mbedtls/private/sha512.h"
#include "mbedtls/private/sha3.h"
#include "mbedtls/private/pkcs5.h"
#include "kat_common.h"

static unsigned char msg_a[PAT_A], msg_long[PAT_LONG];

/* Feed len bytes in chunks of 1, 2, 4, ... 1 + 64*k bytes so block boundaries fall everywhere. */
#define MULTIPART(update_call, buf, len) do { size_t off_ = 0, step_ = 1; \
        while (off_ < (len)) { size_t n_ = (off_ + step_ > (len)) ? (len) - off_ : step_; \
                               const unsigned char *p_ = (buf) + off_; size_t l_ = n_; update_call; \
                               off_ += n_; step_ = (step_ < 64) ? step_ * 2 : step_ + 67; } } while (0)

#if defined(KAT_SHA2)
static void sha1_tests(void)
{
    unsigned char out[20];
    mbedtls_sha1_context ctx;
    mbedtls_sha1((const unsigned char *) "", 0, out);    CHECK(!memcmp(out, sha1_empty, 20), "SHA-1 empty");
    mbedtls_sha1((const unsigned char *) "abc", 3, out); CHECK(!memcmp(out, sha1_abc, 20), "SHA-1 abc");
    mbedtls_sha1(msg_a, PAT_A, out);                     CHECK(!memcmp(out, sha1_a, 20), "SHA-1 1000 bytes");
    mbedtls_sha1_init(&ctx);
    mbedtls_sha1_starts(&ctx);
    MULTIPART(mbedtls_sha1_update(&ctx, p_, l_), msg_long, PAT_LONG);
    mbedtls_sha1_finish(&ctx, out);
    mbedtls_sha1_free(&ctx);
    CHECK(!memcmp(out, sha1_long, 20), "SHA-1 4000 bytes multi-part");
}

static void sha256_tests(int is224, const unsigned char *e_empty, const unsigned char *e_abc,
                         const unsigned char *e_a, const unsigned char *e_long, const char *name)
{
    unsigned char out[32];
    size_t n = is224 ? 28 : 32;
    char what[64];
    mbedtls_sha256_context ctx;
    mbedtls_sha256((const unsigned char *) "", 0, out, is224);    snprintf(what, sizeof(what), "%s empty", name);   CHECK(!memcmp(out, e_empty, n), what);
    mbedtls_sha256((const unsigned char *) "abc", 3, out, is224); snprintf(what, sizeof(what), "%s abc", name);     CHECK(!memcmp(out, e_abc, n), what);
    mbedtls_sha256(msg_a, PAT_A, out, is224);                     snprintf(what, sizeof(what), "%s 1000 bytes", name); CHECK(!memcmp(out, e_a, n), what);
    mbedtls_sha256_init(&ctx);
    mbedtls_sha256_starts(&ctx, is224);
    MULTIPART(mbedtls_sha256_update(&ctx, p_, l_), msg_long, PAT_LONG);
    mbedtls_sha256_finish(&ctx, out);
    mbedtls_sha256_free(&ctx);
    snprintf(what, sizeof(what), "%s 4000 bytes multi-part", name); CHECK(!memcmp(out, e_long, n), what);
}

static void sha512_tests(int is384, const unsigned char *e_empty, const unsigned char *e_abc,
                         const unsigned char *e_a, const unsigned char *e_long, const char *name)
{
    unsigned char out[64];
    size_t n = is384 ? 48 : 64;
    char what[64];
    mbedtls_sha512_context ctx;
    mbedtls_sha512((const unsigned char *) "", 0, out, is384);    snprintf(what, sizeof(what), "%s empty", name);   CHECK(!memcmp(out, e_empty, n), what);
    mbedtls_sha512((const unsigned char *) "abc", 3, out, is384); snprintf(what, sizeof(what), "%s abc", name);     CHECK(!memcmp(out, e_abc, n), what);
    mbedtls_sha512(msg_a, PAT_A, out, is384);                     snprintf(what, sizeof(what), "%s 1000 bytes", name); CHECK(!memcmp(out, e_a, n), what);
    mbedtls_sha512_init(&ctx);
    mbedtls_sha512_starts(&ctx, is384);
    MULTIPART(mbedtls_sha512_update(&ctx, p_, l_), msg_long, PAT_LONG);
    mbedtls_sha512_finish(&ctx, out);
    mbedtls_sha512_free(&ctx);
    snprintf(what, sizeof(what), "%s 4000 bytes multi-part", name); CHECK(!memcmp(out, e_long, n), what);
}

static void hmac_pbkdf2_tests(void)
{
    unsigned char k20[20], k131[131], out[64];
    pat(k20, 20, 3);
    pat(k131, 131, 4);
    static const struct { mbedtls_md_type_t t; size_t n; const unsigned char *s, *l; const char *name; } h[] = {
        { MBEDTLS_MD_SHA1, 20, hmac_sha1_short, hmac_sha1_longkey, "HMAC-SHA-1" },
        { MBEDTLS_MD_SHA256, 32, hmac_sha256_short, hmac_sha256_longkey, "HMAC-SHA-256" },
        { MBEDTLS_MD_SHA512, 64, hmac_sha512_short, hmac_sha512_longkey, "HMAC-SHA-512" },
    };
    for (unsigned i = 0; i < 3; i++) {
        const mbedtls_md_info_t *md = mbedtls_md_info_from_type(h[i].t);
        int r = mbedtls_md_hmac(md, k20, 20, msg_a, PAT_A, out);
        CHECK(md && r == 0 && !memcmp(out, h[i].s, h[i].n), h[i].name);
        r = mbedtls_md_hmac(md, k131, 131, (const unsigned char *) "abc", 3, out);
        CHECK(md && r == 0 && !memcmp(out, h[i].l, h[i].n), h[i].name);
    }
    int r = mbedtls_pkcs5_pbkdf2_hmac_ext(MBEDTLS_MD_SHA1, (const unsigned char *) "password", 8,
                                          (const unsigned char *) "salt", 4, 2, 20, out);
    CHECK(r == 0 && !memcmp(out, pbkdf2_sha1_c2, 20), "PBKDF2-HMAC-SHA-1 RFC 6070 #2");
    r = mbedtls_pkcs5_pbkdf2_hmac_ext(MBEDTLS_MD_SHA256, (const unsigned char *) "passwordPASSWORD", 16,
                                      (const unsigned char *) "saltSALTsalt", 12, 200, 40, out);
    CHECK(r == 0 && !memcmp(out, pbkdf2_sha256_c200, 40), "PBKDF2-HMAC-SHA-256 c=200");
}
#endif

#if defined(KAT_SHA3)
static void sha3_tests(mbedtls_sha3_id id, size_t n, const unsigned char *e_empty, const unsigned char *e_abc,
                       const unsigned char *e_a, const unsigned char *e_long, const char *name)
{
    unsigned char out[64];
    char what[64];
    mbedtls_sha3_context ctx;
    int r = mbedtls_sha3(id, (const unsigned char *) "", 0, out, n);    snprintf(what, sizeof(what), "%s empty", name);   CHECK(!r && !memcmp(out, e_empty, n), what);
    r = mbedtls_sha3(id, (const unsigned char *) "abc", 3, out, n);     snprintf(what, sizeof(what), "%s abc", name);     CHECK(!r && !memcmp(out, e_abc, n), what);
    r = mbedtls_sha3(id, msg_a, PAT_A, out, n);                         snprintf(what, sizeof(what), "%s 1000 bytes", name); CHECK(!r && !memcmp(out, e_a, n), what);
    mbedtls_sha3_init(&ctx);
    r = mbedtls_sha3_starts(&ctx, id);
    MULTIPART(r |= mbedtls_sha3_update(&ctx, p_, l_), msg_long, PAT_B);
    r |= mbedtls_sha3_finish(&ctx, out, n);
    mbedtls_sha3_free(&ctx);
    snprintf(what, sizeof(what), "%s 1500 bytes multi-part", name); CHECK(!r && !memcmp(out, e_long, n), what);
}

static void shake_tests(void)
{
    unsigned char out[64];
    int r = mbedtls_sha3(MBEDTLS_SHA3_SHAKE128, (const unsigned char *) "abc", 3, out, 64);
    CHECK(!r && !memcmp(out, shake128_abc, 64), "SHAKE128 abc");
    r = mbedtls_sha3(MBEDTLS_SHA3_SHAKE128, msg_a, PAT_A, out, 64);
    CHECK(!r && !memcmp(out, shake128_a, 64), "SHAKE128 1000 bytes");
    r = mbedtls_sha3(MBEDTLS_SHA3_SHAKE256, (const unsigned char *) "abc", 3, out, 64);
    CHECK(!r && !memcmp(out, shake256_abc, 64), "SHAKE256 abc");
    r = mbedtls_sha3(MBEDTLS_SHA3_SHAKE256, msg_a, PAT_A, out, 64);
    CHECK(!r && !memcmp(out, shake256_a, 64), "SHAKE256 1000 bytes");
}
#endif

int main(void)
{
    pat(msg_a, PAT_A, 1);
#if defined(KAT_SHA2)
    pat(msg_long, PAT_LONG, 2);
    sha1_tests();
    sha256_tests(1, sha224_empty, sha224_abc, sha224_a, sha224_long, "SHA-224");
    sha256_tests(0, sha256_empty, sha256_abc, sha256_a, sha256_long, "SHA-256");
    sha512_tests(1, sha384_empty, sha384_abc, sha384_a, sha384_long, "SHA-384");
    sha512_tests(0, sha512_empty, sha512_abc, sha512_a, sha512_long, "SHA-512");
    hmac_pbkdf2_tests();
#elif defined(KAT_SHA3)
    pat(msg_long, PAT_B, 2);
    sha3_tests(MBEDTLS_SHA3_224, 28, sha3_224_empty, sha3_224_abc, sha3_224_a, sha3_224_long, "SHA3-224");
    sha3_tests(MBEDTLS_SHA3_256, 32, sha3_256_empty, sha3_256_abc, sha3_256_a, sha3_256_long, "SHA3-256");
    sha3_tests(MBEDTLS_SHA3_384, 48, sha3_384_empty, sha3_384_abc, sha3_384_a, sha3_384_long, "SHA3-384");
    sha3_tests(MBEDTLS_SHA3_512, 64, sha3_512_empty, sha3_512_abc, sha3_512_a, sha3_512_long, "SHA3-512");
    shake_tests();
#else
#error "define KAT_SHA2 or KAT_SHA3"
#endif
    return kat_done();
}
