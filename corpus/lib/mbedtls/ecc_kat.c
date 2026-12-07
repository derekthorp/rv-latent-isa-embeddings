/* Elliptic-curve known-answer tests through the legacy ecp/ecdsa API (the upstream ecp
 * self test does 25 scalar multiplications, ~350M instructions, too long for the corpus;
 * one P-256 multiplication is ~15M on RV32 at -Os).
 *   -DKAT_ECDSA_SIGN:   deterministic ECDSA P-256/SHA-256, RFC 6979 A.2.5 message "sample":
 *                       sign must reproduce (r, s) (~20M instructions).
 *   -DKAT_ECDSA_VERIFY: verify that RFC signature with the RFC public key (~27M instructions).
 *   Sign and verify are separate programs so each stays well inside the Spike timeout.
 *   -DKAT_X25519: X25519 scalar multiplication, RFC 7748 section 5.2 first vector. */
#define MBEDTLS_DECLARE_PRIVATE_IDENTIFIERS
#include "mbedtls/build_info.h"
#include "mbedtls/private/ecp.h"
#include "mbedtls/private/ecdsa.h"
#include "mbedtls/private/sha256.h"
#include "kat_common.h"
#include <stdint.h>

/* Blinding randomness for the scalar multiplication; any value gives the same result. */
static int rng(void *p, unsigned char *out, size_t n)
{
    static uint32_t s = 0x9E3779B9u;
    (void) p;
    for (size_t i = 0; i < n; i++) {
        s ^= s << 13; s ^= s >> 17; s ^= s << 5;
        out[i] = (unsigned char) s;
    }
    return 0;
}

static void unhex(const char *h, unsigned char *out)
{
    for (; h[0] && h[1]; h += 2) {
        unsigned v = 0;
        for (int k = 0; k < 2; k++) {
            char c = h[k];
            v = v * 16 + (unsigned) (c <= '9' ? c - '0' : (c | 0x20) - 'a' + 10);
        }
        *out++ = (unsigned char) v;
    }
}

#if defined(KAT_ECDSA_SIGN) || defined(KAT_ECDSA_VERIFY)
static void ecdsa_p256(void)
{
    mbedtls_ecp_group grp;
    mbedtls_ecp_point Q;
    mbedtls_mpi d, r, s, er, es;
    unsigned char hash[32], q[65];
    mbedtls_ecp_group_init(&grp);
    mbedtls_ecp_point_init(&Q);
    mbedtls_mpi_init(&d); mbedtls_mpi_init(&r); mbedtls_mpi_init(&s);
    mbedtls_mpi_init(&er); mbedtls_mpi_init(&es);

    int ret = mbedtls_ecp_group_load(&grp, MBEDTLS_ECP_DP_SECP256R1);
    ret |= mbedtls_mpi_read_string(&d, 16, "C9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721");
    ret |= mbedtls_mpi_read_string(&er, 16, "EFD48B2AACB6A8FD1140DD9CD45E81D69D2C877B56AAF991C34D0EA84EAF3716");
    ret |= mbedtls_mpi_read_string(&es, 16, "F7CB1C942D657C41D436C7A1B6E29F65F3E900DBB9AFF4064DC4AB2F843ACDA8");
    q[0] = 0x04;
    unhex("60FED4BA255A9D31C961EB74C6356D68C049B8923B61FA6CE669622E60F29FB6"
          "7903FE1008B8BC99A41AE9E95628BC64F2F1B20C2D7E9F5177A3C294D4462299", q + 1);
    ret |= mbedtls_ecp_point_read_binary(&grp, &Q, q, sizeof(q));
    ret |= mbedtls_ecp_check_pubkey(&grp, &Q);
    ret |= mbedtls_sha256((const unsigned char *) "sample", 6, hash, 0);
    CHECK(ret == 0, "P-256 setup and public key check");

#if defined(KAT_ECDSA_SIGN)
    ret = mbedtls_ecdsa_sign_det_ext(&grp, &r, &s, &d, hash, 32, MBEDTLS_MD_SHA256, rng, NULL);
    CHECK(ret == 0 && mbedtls_mpi_cmp_mpi(&r, &er) == 0 && mbedtls_mpi_cmp_mpi(&s, &es) == 0,
          "ECDSA P-256 SHA-256 deterministic sign (RFC 6979 A.2.5)");
#else
    ret = mbedtls_ecdsa_verify(&grp, hash, 32, &Q, &er, &es);
    CHECK(ret == 0, "ECDSA P-256 verify RFC 6979 signature");
#endif

    mbedtls_ecp_group_free(&grp);
    mbedtls_ecp_point_free(&Q);
    mbedtls_mpi_free(&d); mbedtls_mpi_free(&r); mbedtls_mpi_free(&s);
    mbedtls_mpi_free(&er); mbedtls_mpi_free(&es);
}
#endif

#if defined(KAT_X25519)
static void x25519(void)
{
    mbedtls_ecp_group grp;
    mbedtls_ecp_point P, R;
    mbedtls_mpi k;
    unsigned char sk[32], u[32], exp[32], out[32];
    size_t olen = 0;
    mbedtls_ecp_group_init(&grp);
    mbedtls_ecp_point_init(&P);
    mbedtls_ecp_point_init(&R);
    mbedtls_mpi_init(&k);

    unhex("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4", sk);
    unhex("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c", u);
    unhex("c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552", exp);
    sk[0] &= 248; sk[31] &= 127; sk[31] |= 64;   /* RFC 7748 decodeScalar25519 */
    u[31] &= 127;                                  /* decodeUCoordinate */
    int ret = mbedtls_ecp_group_load(&grp, MBEDTLS_ECP_DP_CURVE25519);
    ret |= mbedtls_mpi_read_binary_le(&k, sk, 32);
    ret |= mbedtls_ecp_point_read_binary(&grp, &P, u, 32);
    ret |= mbedtls_ecp_mul(&grp, &R, &k, &P, rng, NULL);
    ret |= mbedtls_ecp_point_write_binary(&grp, &R, MBEDTLS_ECP_PF_UNCOMPRESSED, &olen, out, sizeof(out));
    CHECK(ret == 0 && olen == 32 && !memcmp(out, exp, 32), "X25519 RFC 7748 5.2 vector 1");

    mbedtls_ecp_group_free(&grp);
    mbedtls_ecp_point_free(&P);
    mbedtls_ecp_point_free(&R);
    mbedtls_mpi_free(&k);
}
#endif

int main(void)
{
#if defined(KAT_ECDSA_SIGN) || defined(KAT_ECDSA_VERIFY)
    ecdsa_p256();
#elif defined(KAT_X25519)
    x25519();
#else
#error "define KAT_ECDSA_SIGN, KAT_ECDSA_VERIFY or KAT_X25519"
#endif
    return kat_done();
}
