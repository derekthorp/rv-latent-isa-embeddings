/* Mbed TLS (TLS/X.509 layer) config for the corpus: crypto only.
 * No networking, timing, SSL/TLS or X.509; the crypto itself is configured by
 * crypto_config_user.h on top of TF-PSA-Crypto's defaults. */
#define MBEDTLS_CONFIG_VERSION 0x04000000
#define MBEDTLS_ERROR_C
#define MBEDTLS_VERSION_C
