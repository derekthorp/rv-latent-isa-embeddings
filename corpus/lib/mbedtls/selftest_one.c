/* Runs a fixed list of Mbed TLS / TF-PSA-Crypto built-in self tests (unmodified,
 * from the library itself). The list comes from -DSELF_TESTS=fn1,fn2,...
 * main() returns 0 only if every self test returned 0. Verbose output goes to stdout. */
#define MBEDTLS_DECLARE_PRIVATE_IDENTIFIERS
#include "mbedtls/build_info.h"
#include "mbedtls/private/hmac_drbg.h"
#include "mbedtls/private/ctr_drbg.h"
#include "mbedtls/private/entropy.h"
#include "mbedtls/private/gcm.h"
#include "mbedtls/private/ccm.h"
#include "mbedtls/private/cmac.h"
#include "mbedtls/private/md5.h"
#include "mbedtls/private/ripemd160.h"
#include "mbedtls/private/sha1.h"
#include "mbedtls/private/sha256.h"
#include "mbedtls/private/sha512.h"
#include "mbedtls/private/sha3.h"
#include "mbedtls/private/aes.h"
#include "mbedtls/private/camellia.h"
#include "mbedtls/private/aria.h"
#include "mbedtls/private/chacha20.h"
#include "mbedtls/private/poly1305.h"
#include "mbedtls/private/chachapoly.h"
#include "mbedtls/base64.h"
#include "mbedtls/private/bignum.h"
#include "mbedtls/private/rsa.h"
#include "mbedtls/private/pkcs5.h"
#include "mbedtls/private/ecp.h"
#include "mbedtls/private/ecjpake.h"
#include "mbedtls/nist_kw.h"
#include <stdio.h>

#ifndef SELF_TESTS
#error "define SELF_TESTS=mbedtls_xxx_self_test[,...]"
#endif

static int (*const tests[])(int) = { SELF_TESTS };

int main(void)
{
    int failed = 0;
    for (unsigned i = 0; i < sizeof(tests) / sizeof(tests[0]); i++) {
        if (tests[i](1) != 0) {
            failed++;
        }
    }
    printf("%s: %d of %u self tests failed\n", failed ? "FAIL" : "PASS", failed,
           (unsigned) (sizeof(tests) / sizeof(tests[0])));
    return failed != 0;
}
