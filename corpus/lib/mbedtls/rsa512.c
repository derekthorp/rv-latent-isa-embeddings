/* RSA through the PSA Crypto API with a 512-bit key (the upstream RSA self test uses a
 * 1024-bit key, ~95M instructions; one 512-bit private-key operation here is ~16M because
 * the bignum code is constant-time). Each build does exactly one private-key operation:
 *   -DKAT_RSA_SIGN: import a PKCS#1 DER key pair (ASN.1/RSA key parser), PKCS#1 v1.5 SHA-256
 *                   signature must equal OpenSSL's (gen_kat.py), verify it, reject a tampered one.
 *   -DKAT_RSA_OAEP: OAEP(SHA-1) with a label, encrypt (public key, random padding) then
 *                   decrypt (private key) must round-trip. SHA-256 OAEP needs a key >= 528 bits.
 * Randomness comes from the deterministic platform entropy. */
#include "psa/crypto.h"
#include "kat_common.h"

static psa_key_id_t import_rsa(psa_algorithm_t alg, psa_key_usage_t usage)
{
    psa_key_attributes_t a = PSA_KEY_ATTRIBUTES_INIT;
    psa_key_id_t id = 0;
    psa_set_key_type(&a, PSA_KEY_TYPE_RSA_KEY_PAIR);
    psa_set_key_algorithm(&a, alg);
    psa_set_key_usage_flags(&a, usage);
    return psa_import_key(&a, rsa512_der, sizeof(rsa512_der), &id) == PSA_SUCCESS ? id : 0;
}

int main(void)
{
    if (psa_crypto_init() != PSA_SUCCESS) {
        printf("FAIL psa_crypto_init\n");
        return 1;
    }
#if defined(KAT_RSA_SIGN)
    unsigned char hash[32], sig[64];
    size_t hlen = 0, slen = 0;
    psa_hash_compute(PSA_ALG_SHA_256, (const unsigned char *) "corpus", 6, hash, sizeof(hash), &hlen);
    psa_algorithm_t v15 = PSA_ALG_RSA_PKCS1V15_SIGN(PSA_ALG_SHA_256);
    psa_key_id_t k = import_rsa(v15, PSA_KEY_USAGE_SIGN_HASH | PSA_KEY_USAGE_VERIFY_HASH);
    CHECK(k != 0, "import 512-bit RSA key pair (PKCS#1 DER)");
    CHECK(psa_sign_hash(k, v15, hash, 32, sig, sizeof(sig), &slen) == PSA_SUCCESS && slen == 64 &&
          !memcmp(sig, rsa512_sig_sha256, 64), "RSA PKCS#1 v1.5 SHA-256 sign matches OpenSSL");
    CHECK(psa_verify_hash(k, v15, hash, 32, rsa512_sig_sha256, 64) == PSA_SUCCESS, "RSA PKCS#1 v1.5 verify");
    memcpy(sig, rsa512_sig_sha256, 64);
    sig[10] ^= 0x01;
    CHECK(psa_verify_hash(k, v15, hash, 32, sig, 64) == PSA_ERROR_INVALID_SIGNATURE,
          "RSA PKCS#1 v1.5 rejects tampered signature");
    psa_destroy_key(k);
#elif defined(KAT_RSA_OAEP)
    psa_algorithm_t alg = PSA_ALG_RSA_OAEP(PSA_ALG_SHA_1);
    unsigned char msg[20], ct[64], back[64];
    size_t clen = 0, plen = 0;
    pat(msg, sizeof(msg), 9);
    psa_key_id_t k = import_rsa(alg, PSA_KEY_USAGE_ENCRYPT | PSA_KEY_USAGE_DECRYPT);
    CHECK(k != 0, "import 512-bit RSA key pair (PKCS#1 DER)");
    CHECK(psa_asymmetric_encrypt(k, alg, msg, sizeof(msg), (const unsigned char *) "label", 5,
                                 ct, sizeof(ct), &clen) == PSA_SUCCESS && clen == 64, "RSA OAEP SHA-1 encrypt");
    CHECK(psa_asymmetric_decrypt(k, alg, ct, clen, (const unsigned char *) "label", 5,
                                 back, sizeof(back), &plen) == PSA_SUCCESS &&
          plen == sizeof(msg) && !memcmp(back, msg, plen), "RSA OAEP SHA-1 decrypt round trip");
    psa_destroy_key(k);
#else
#error "define KAT_RSA_SIGN or KAT_RSA_OAEP"
#endif
    mbedtls_psa_crypto_free();
    return kat_done();
}
