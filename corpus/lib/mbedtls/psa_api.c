/* PSA Crypto API workload: the public API path of TF-PSA-Crypto (key slots, the
 * driver-dispatch layer, the PSA DRBG) which the legacy per-module self tests skip.
 * Known-answer tests for SHA-256, HMAC-SHA-256, HKDF-SHA-256 and AES-128-GCM;
 * multi-part SHA-512; round trips for ChaCha20-Poly1305 and AES-256-CBC-PKCS7.
 * (Public-key operations live in rsa512.c / ecc_kat.c: each P-256 or RSA private-key
 * operation costs 10-20M instructions on RV32.)
 * Randomness comes from the deterministic platform entropy, so runs are identical.
 * main() returns 0 only if every check passed. */
#include "psa/crypto.h"
#include <stdio.h>
#include <string.h>

static int failures;
#define CHECK(cond, what) do { if (!(cond)) { printf("FAIL %s (line %d)\n", what, __LINE__); failures++; } \
                               else { printf("ok   %s\n", what); } } while (0)
#define PSA_OK(expr) ((expr) == PSA_SUCCESS)

static int unhex(const char *h, unsigned char *out)
{
    int n = 0;
    for (; h[0] && h[1]; h += 2) {
        unsigned v;
        sscanf(h, "%2x", &v);
        out[n++] = (unsigned char) v;
    }
    return n;
}

static psa_key_id_t import(psa_key_type_t type, psa_algorithm_t alg, psa_key_usage_t usage,
                           const unsigned char *key, size_t len)
{
    psa_key_attributes_t a = PSA_KEY_ATTRIBUTES_INIT;
    psa_key_id_t id = 0;
    psa_set_key_type(&a, type);
    psa_set_key_algorithm(&a, alg);
    psa_set_key_usage_flags(&a, usage);
    if (!PSA_OK(psa_import_key(&a, key, len, &id))) {
        return 0;
    }
    return id;
}

static void test_hash(void)
{
    unsigned char exp[32], out[32];
    size_t olen = 0;
    unhex("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", exp);
    CHECK(PSA_OK(psa_hash_compute(PSA_ALG_SHA_256, (const unsigned char *) "abc", 3,
                                  out, sizeof(out), &olen)) && olen == 32 &&
          memcmp(out, exp, 32) == 0, "SHA-256 abc");

    /* Multi-part, 1000 x 'a' in uneven chunks, compared with one-shot. */
    static unsigned char buf[1000];
    memset(buf, 'a', sizeof(buf));
    psa_hash_operation_t op = PSA_HASH_OPERATION_INIT;
    int ok = PSA_OK(psa_hash_setup(&op, PSA_ALG_SHA_512));
    for (size_t off = 0, step = 1; off < sizeof(buf); off += step, step = step * 2 + 1) {
        size_t n = (off + step > sizeof(buf)) ? sizeof(buf) - off : step;
        ok = ok && PSA_OK(psa_hash_update(&op, buf + off, n));
    }
    unsigned char multi[64], single[64];
    ok = ok && PSA_OK(psa_hash_finish(&op, multi, sizeof(multi), &olen));
    ok = ok && PSA_OK(psa_hash_compute(PSA_ALG_SHA_512, buf, sizeof(buf), single, sizeof(single), &olen));
    CHECK(ok && memcmp(multi, single, 64) == 0, "SHA-512 multi-part == one-shot");
}

static void test_hmac_hkdf(void)
{
    unsigned char exp[64], mac[32];
    size_t mlen = 0;
    unhex("5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843", exp);
    psa_key_id_t k = import(PSA_KEY_TYPE_HMAC, PSA_ALG_HMAC(PSA_ALG_SHA_256),
                            PSA_KEY_USAGE_SIGN_MESSAGE | PSA_KEY_USAGE_VERIFY_MESSAGE,
                            (const unsigned char *) "Jefe", 4);
    const char *msg = "what do ya want for nothing?";
    CHECK(k && PSA_OK(psa_mac_compute(k, PSA_ALG_HMAC(PSA_ALG_SHA_256), (const unsigned char *) msg,
                                      strlen(msg), mac, sizeof(mac), &mlen)) &&
          mlen == 32 && memcmp(mac, exp, 32) == 0, "HMAC-SHA-256 RFC 4231 #2");
    CHECK(PSA_OK(psa_mac_verify(k, PSA_ALG_HMAC(PSA_ALG_SHA_256), (const unsigned char *) msg,
                                strlen(msg), mac, 32)), "HMAC verify");
    psa_destroy_key(k);

    /* HKDF RFC 5869 test case 1 */
    unsigned char ikm[22], salt[13], info[10], okm[42];
    memset(ikm, 0x0b, sizeof(ikm));
    for (int i = 0; i < 13; i++) salt[i] = (unsigned char) i;
    for (int i = 0; i < 10; i++) info[i] = (unsigned char) (0xf0 + i);
    unhex("3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865", exp);
    psa_key_derivation_operation_t d = PSA_KEY_DERIVATION_OPERATION_INIT;
    int ok = PSA_OK(psa_key_derivation_setup(&d, PSA_ALG_HKDF(PSA_ALG_SHA_256)));
    ok = ok && PSA_OK(psa_key_derivation_input_bytes(&d, PSA_KEY_DERIVATION_INPUT_SALT, salt, 13));
    ok = ok && PSA_OK(psa_key_derivation_input_bytes(&d, PSA_KEY_DERIVATION_INPUT_SECRET, ikm, 22));
    ok = ok && PSA_OK(psa_key_derivation_input_bytes(&d, PSA_KEY_DERIVATION_INPUT_INFO, info, 10));
    ok = ok && PSA_OK(psa_key_derivation_output_bytes(&d, okm, 42));
    psa_key_derivation_abort(&d);
    CHECK(ok && memcmp(okm, exp, 42) == 0, "HKDF-SHA-256 RFC 5869 #1");
}

static void test_aead_cipher(void)
{
    unsigned char key[32] = { 0 }, nonce[12] = { 0 }, pt[64] = { 0 }, ct[64 + 16], back[64], exp[32];
    size_t clen = 0, plen = 0;
    unhex("0388dace60b6a392f328c2b971b2fe78ab6e47d42cec13bdf53a67b21257bddf", exp);
    psa_key_id_t k = import(PSA_KEY_TYPE_AES, PSA_ALG_GCM, PSA_KEY_USAGE_ENCRYPT | PSA_KEY_USAGE_DECRYPT, key, 16);
    CHECK(k && PSA_OK(psa_aead_encrypt(k, PSA_ALG_GCM, nonce, 12, NULL, 0, pt, 16, ct, sizeof(ct), &clen)) &&
          clen == 32 && memcmp(ct, exp, 32) == 0, "AES-128-GCM NIST #2");
    CHECK(PSA_OK(psa_aead_decrypt(k, PSA_ALG_GCM, nonce, 12, NULL, 0, ct, clen, back, sizeof(back), &plen)) &&
          plen == 16 && memcmp(back, pt, 16) == 0, "AES-128-GCM decrypt");
    ct[3] ^= 1;
    CHECK(psa_aead_decrypt(k, PSA_ALG_GCM, nonce, 12, NULL, 0, ct, clen, back, sizeof(back), &plen) ==
          PSA_ERROR_INVALID_SIGNATURE, "AES-128-GCM rejects tampered ciphertext");
    psa_destroy_key(k);

    for (int i = 0; i < 32; i++) key[i] = (unsigned char) (i * 7 + 1);
    for (int i = 0; i < 64; i++) pt[i] = (unsigned char) (i * 13);
    const unsigned char ad[] = "additional data";
    k = import(PSA_KEY_TYPE_CHACHA20, PSA_ALG_CHACHA20_POLY1305, PSA_KEY_USAGE_ENCRYPT | PSA_KEY_USAGE_DECRYPT, key, 32);
    int ok = k && PSA_OK(psa_aead_encrypt(k, PSA_ALG_CHACHA20_POLY1305, nonce, 12, ad, sizeof(ad), pt, 64,
                                          ct, sizeof(ct), &clen));
    ok = ok && PSA_OK(psa_aead_decrypt(k, PSA_ALG_CHACHA20_POLY1305, nonce, 12, ad, sizeof(ad), ct, clen,
                                       back, sizeof(back), &plen));
    CHECK(ok && plen == 64 && memcmp(back, pt, 64) == 0, "ChaCha20-Poly1305 round trip");
    psa_destroy_key(k);

    unsigned char cbc[16 + 64 + 16];
    k = import(PSA_KEY_TYPE_AES, PSA_ALG_CBC_PKCS7, PSA_KEY_USAGE_ENCRYPT | PSA_KEY_USAGE_DECRYPT, key, 32);
    ok = k && PSA_OK(psa_cipher_encrypt(k, PSA_ALG_CBC_PKCS7, pt, 50, cbc, sizeof(cbc), &clen));
    ok = ok && PSA_OK(psa_cipher_decrypt(k, PSA_ALG_CBC_PKCS7, cbc, clen, back, sizeof(back), &plen));
    CHECK(ok && clen == 16 + 64 && plen == 50 && memcmp(back, pt, 50) == 0, "AES-256-CBC-PKCS7 round trip");
    psa_destroy_key(k);
}

int main(void)
{
    if (!PSA_OK(psa_crypto_init())) {
        printf("FAIL psa_crypto_init\n");
        return 1;
    }
    unsigned char rnd[32];
    CHECK(PSA_OK(psa_generate_random(rnd, sizeof(rnd))), "psa_generate_random");
    test_hash();
    test_hmac_hkdf();
    test_aead_cipher();
    mbedtls_psa_crypto_free();
    printf("%s: %d failures\n", failures ? "FAIL" : "PASS", failures);
    return failures != 0;
}
