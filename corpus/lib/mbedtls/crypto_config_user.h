/* TF-PSA-Crypto user config for the bare-metal RV32 corpus (pk + newlib).
 * Included after the stock psa/crypto_config.h via TF_PSA_CRYPTO_USER_CONFIG_FILE,
 * so everything not touched here keeps the upstream default (all algorithms on).
 * Removes everything that needs an OS: files, wall-clock time, OS entropy,
 * persistent key storage, threading, x86/Arm hardware acceleration. */
#undef MBEDTLS_FS_IO
#undef MBEDTLS_HAVE_TIME
#undef MBEDTLS_HAVE_TIME_DATE
#undef MBEDTLS_THREADING_C
#undef MBEDTLS_THREADING_PTHREAD
#undef MBEDTLS_PSA_CRYPTO_STORAGE_C
#undef MBEDTLS_PSA_ITS_FILE_C
#undef MBEDTLS_AESNI_C
#undef MBEDTLS_AESCE_C
/* No /dev/random: entropy comes from a deterministic mbedtls_platform_get_entropy()
 * in corpus/lib/mbedtls/platform_entropy.c, so every run is bit-identical. */
#undef MBEDTLS_PSA_BUILTIN_GET_ENTROPY
#define MBEDTLS_PSA_DRIVER_GET_ENTROPY
