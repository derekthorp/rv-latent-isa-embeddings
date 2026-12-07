/* AES known-answer tests through the mbedtls_aes_* API (the upstream self test iterates
 * each ECB/CBC vector 10000 times, ~140M instructions, too long for the corpus):
 * FIPS-197 Appendix C single-block ECB for 128/192/256-bit keys (encrypt and decrypt),
 * then for 128- and 256-bit keys: CBC (1008 bytes), CFB128, CFB8, OFB and CTR (1000 bytes each)
 * checked against the SHA-256 of OpenSSL's ciphertext (gen_kat.py) and decrypted back.
 * (XTS is not built: TF-PSA-Crypto has no PSA_WANT_ALG_XTS, so MBEDTLS_CIPHER_MODE_XTS is off.) */
#define MBEDTLS_DECLARE_PRIVATE_IDENTIFIERS
#include "mbedtls/build_info.h"
#include "mbedtls/private/aes.h"
#include "mbedtls/private/sha256.h"
#include "kat_common.h"

#define N 1008
static unsigned char pt[N], ct[N], back[N];

static void fips197(void)
{
    static const unsigned char ptx[16] = { 0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77,
                                           0x88, 0x99, 0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff };
    static const unsigned char exp[3][16] = {
        { 0x69, 0xc4, 0xe0, 0xd8, 0x6a, 0x7b, 0x04, 0x30, 0xd8, 0xcd, 0xb7, 0x80, 0x70, 0xb4, 0xc5, 0x5a },
        { 0xdd, 0xa9, 0x7c, 0xa4, 0x86, 0x4c, 0xdf, 0xe0, 0x6e, 0xaf, 0x70, 0xa0, 0xec, 0x0d, 0x71, 0x91 },
        { 0x8e, 0xa2, 0xb7, 0xca, 0x51, 0x67, 0x45, 0xbf, 0xea, 0xfc, 0x49, 0x90, 0x4b, 0x49, 0x60, 0x89 },
    };
    unsigned char key[32], out[16], dec[16];
    for (int i = 0; i < 32; i++) key[i] = (unsigned char) i;
    for (int k = 0; k < 3; k++) {
        mbedtls_aes_context e, d;
        mbedtls_aes_init(&e);
        mbedtls_aes_init(&d);
        int r = mbedtls_aes_setkey_enc(&e, key, 128 + 64 * k);
        r |= mbedtls_aes_setkey_dec(&d, key, 128 + 64 * k);
        r |= mbedtls_aes_crypt_ecb(&e, MBEDTLS_AES_ENCRYPT, ptx, out);
        r |= mbedtls_aes_crypt_ecb(&d, MBEDTLS_AES_DECRYPT, out, dec);
        CHECK(!r && !memcmp(out, exp[k], 16) && !memcmp(dec, ptx, 16),
              k == 0 ? "AES-128 ECB FIPS-197" : k == 1 ? "AES-192 ECB FIPS-197" : "AES-256 ECB FIPS-197");
        mbedtls_aes_free(&e);
        mbedtls_aes_free(&d);
    }
}

static int digest_is(const unsigned char *buf, size_t n, const unsigned char *exp)
{
    unsigned char h[32];
    return mbedtls_sha256(buf, n, h, 0) == 0 && memcmp(h, exp, 32) == 0;
}

static void modes(int bits, const unsigned char *d_cbc, const unsigned char *d_cfb, const unsigned char *d_cfb8,
                  const unsigned char *d_ofb, const unsigned char *d_ctr)
{
    unsigned char key[32], iv0[16], iv[16], sb[16];
    size_t off;
    char what[48];
    mbedtls_aes_context e, d;
    pat(key, 32, 6);
    pat(iv0, 16, 7);
    mbedtls_aes_init(&e);
    mbedtls_aes_init(&d);
    int r = mbedtls_aes_setkey_enc(&e, key, bits) | mbedtls_aes_setkey_dec(&d, key, bits);

#define ROUND(name, len, enc_call, dec_call, dig) do { \
        memcpy(iv, iv0, 16); off = 0; int r1 = enc_call; \
        memcpy(iv, iv0, 16); off = 0; int r2 = dec_call; \
        snprintf(what, sizeof(what), "AES-%d-%s", bits, name); \
        CHECK(!r && !r1 && !r2 && digest_is(ct, len, dig) && !memcmp(back, pt, len), what); } while (0)

    ROUND("CBC", 1008, mbedtls_aes_crypt_cbc(&e, MBEDTLS_AES_ENCRYPT, 1008, iv, pt, ct),
          mbedtls_aes_crypt_cbc(&d, MBEDTLS_AES_DECRYPT, 1008, iv, ct, back), d_cbc);
    ROUND("CFB128", 1000, mbedtls_aes_crypt_cfb128(&e, MBEDTLS_AES_ENCRYPT, 1000, &off, iv, pt, ct),
          mbedtls_aes_crypt_cfb128(&e, MBEDTLS_AES_DECRYPT, 1000, &off, iv, ct, back), d_cfb);
    ROUND("CFB8", 1000, mbedtls_aes_crypt_cfb8(&e, MBEDTLS_AES_ENCRYPT, 1000, iv, pt, ct),
          mbedtls_aes_crypt_cfb8(&e, MBEDTLS_AES_DECRYPT, 1000, iv, ct, back), d_cfb8);
    ROUND("OFB", 1000, mbedtls_aes_crypt_ofb(&e, 1000, &off, iv, pt, ct),
          mbedtls_aes_crypt_ofb(&e, 1000, &off, iv, ct, back), d_ofb);
    ROUND("CTR", 1000, mbedtls_aes_crypt_ctr(&e, 1000, &off, iv, sb, pt, ct),
          mbedtls_aes_crypt_ctr(&e, 1000, &off, iv, sb, ct, back), d_ctr);
    mbedtls_aes_free(&e);
    mbedtls_aes_free(&d);

}

int main(void)
{
    pat(pt, N, 5);
    fips197();
    modes(128, aes128_cbc_digest, aes128_cfb_digest, aes128_cfb8_digest, aes128_ofb_digest, aes128_ctr_digest);
    modes(256, aes256_cbc_digest, aes256_cfb_digest, aes256_cfb8_digest, aes256_ofb_digest, aes256_ctr_digest);
    return kat_done();
}
