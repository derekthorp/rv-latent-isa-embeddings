/* Deterministic "entropy" source for MBEDTLS_PSA_DRIVER_GET_ENTROPY: the corpus
 * needs bit-identical runs, not secrecy. A fixed-seed xorshift32 stream. */
#include "mbedtls/build_info.h"
#include "mbedtls/platform.h"
#include <stdint.h>
#include <stddef.h>

int mbedtls_platform_get_entropy(psa_driver_get_entropy_flags_t flags,
                                 size_t *estimate_bits,
                                 unsigned char *output, size_t output_size)
{
    static uint32_t s = 0x2545F491u;
    (void) flags;
    for (size_t i = 0; i < output_size; i++) {
        s ^= s << 13; s ^= s >> 17; s ^= s << 5;
        output[i] = (unsigned char) (s >> 24);
    }
    *estimate_bits = 8 * output_size;
    return 0;
}
