#!/usr/bin/env bash
# Mbed TLS 4.x (the crypto lives in the tf-psa-crypto submodule): 16 self-checking programs.
#  - 7 run the library's own unmodified mbedtls_*_self_test() functions through
#    corpus/lib/mbedtls/selftest_one.c (main() returns 0 only if every self test passed);
#  - 9 are hand-written known-answer programs over the module and PSA APIs, used where the
#    upstream self test runs for 100M+ instructions on RV32 (AES and SHA iterate a million
#    bytes / 10000 blocks, RSA-1024, 25 ECP multiplications, ECJPAKE ~1.2B). Their expected
#    values come from Python hashlib / the OpenSSL CLI via gen_kat.py -> kat_expected.h.
# Each program stays under ~40M user instructions at -Os.
#
# Config: TF-PSA-Crypto defaults (all algorithms) minus everything needing an OS, see
# corpus/lib/mbedtls/crypto_config_user.h; the TLS/X.509 layer is not built (mbedtls_config.h).
# Entropy is a fixed-seed generator (platform_entropy.c), so every run is deterministic.
# corpus/lib/mbedtls/gen/ holds the files upstream generates at build time (driver-dispatch
# wrappers and config checks), produced once with tf-psa-crypto/scripts/generate_driver_wrappers.py
# and generate_config_checks.py (needs python jinja2 + jsonschema), so this driver needs no Python.
#
# The crypto library is compiled once per opt level with the same flags build_one uses into
# corpus/build/mbedtls/lib/<opt>/libtfpsacrypto.a; each program links only the objects it needs.
# Setup: git -C third_party/mbedtls submodule update --init --depth 1 --recursive
source "$(dirname "$0")/../common.sh"
LIB=mbedtls
SRC="$CORPUS_ROOT/third_party/mbedtls"
T="$SRC/tf-psa-crypto"
HERE="$CORPUS_ROOT/corpus/lib/mbedtls"
COMMIT=$(git -C "$SRC" rev-parse HEAD)
[ -f "$T/core/psa_crypto.c" ] || { echo "tf-psa-crypto submodule missing: git -C $SRC submodule update --init --depth 1 --recursive"; exit 1; }

INC=(-I"$HERE/gen" -I"$T/include" -I"$T/drivers/builtin/include" -I"$T/drivers/builtin/src"
     -I"$T/drivers/pqcp/include" -I"$T/core" -I"$T/dispatch" -I"$T/utilities" -I"$T/platform"
     -I"$T/extras" -I"$SRC/include"
     -DTF_PSA_CRYPTO_USER_CONFIG_FILE="\"$HERE/crypto_config_user.h\""
     -DMBEDTLS_CONFIG_FILE="\"$HERE/mbedtls_config.h\"")
LIB_SRCS=("$T"/core/*.c "$T"/drivers/builtin/src/*.c "$T"/drivers/pqcp/src/*.c "$T"/extras/*.c
          "$T"/platform/*.c "$T"/utilities/*.c "$HERE"/gen/*.c "$HERE"/platform_entropy.c)

# Build libtfpsacrypto.a for one opt level unless it is newer than every source and config file.
build_lib() {
  local opt="$1" odir="$CORPUS_ROOT/corpus/build/$LIB/lib/$opt"
  local a="$odir/libtfpsacrypto.a"
  if [ -f "$a" ] && [ -z "$(find "${LIB_SRCS[@]}" "$HERE"/*.h -newer "$a" 2>/dev/null | head -1)" ]; then
    echo "$a"; return 0
  fi
  rm -rf "$odir"; mkdir -p "$odir"
  local flags="$TARGET_FLAGS -$opt $COMMON_CFLAGS"
  printf '%s\0' "${LIB_SRCS[@]}" | xargs -0 -P "${JOBS:-4}" -I{} sh -c \
    'f="$1"; shift; o="$1"; shift; b=$(basename "$f" .c); case "$f" in */gen/*) b="gen_$b";; esac; exec "$@" -c "$f" -o "$o/$b.o"' \
    _ {} "$odir" $CC $flags "${INC[@]}" >> "$(build_log "$LIB")" 2>&1 || { echo "  FAIL library build $opt (see $(build_log "$LIB"))" >&2; return 1; }
  riscv64-unknown-elf-ar rcs "$a" "$odir"/*.o || return 1
  echo "$a"
}

# Unmodified upstream self tests, run by selftest_one.c: prog -> comma-separated mbedtls_*_self_test.
# Self tests that run for 100M+ instructions on RV32 (aes, sha*, pkcs5, rsa, ecp, ecjpake) are
# replaced by the known-answer programs below.
SELFTESTS=(
  "gcm               mbedtls_gcm_self_test"
  "ccm_cmac          mbedtls_ccm_self_test,mbedtls_cmac_self_test"
  "chachapoly        mbedtls_chacha20_self_test,mbedtls_poly1305_self_test,mbedtls_chachapoly_self_test"
  "camellia_aria     mbedtls_camellia_self_test,mbedtls_aria_self_test"
  "md5_rmd160_b64    mbedtls_md5_self_test,mbedtls_ripemd160_self_test,mbedtls_base64_self_test"
  "drbg              mbedtls_ctr_drbg_self_test,mbedtls_hmac_drbg_self_test,mbedtls_entropy_self_test"
  "mpi               mbedtls_mpi_self_test"
)
# Hand-written known-answer programs: prog -> source and defines (expected values in kat_expected.h).
KATS=(
  "sha2              hash_kat.c  -DKAT_SHA2"
  "sha3              hash_kat.c  -DKAT_SHA3"
  "aes_modes         aes_modes.c"
  "rsa_sign          rsa512.c    -DKAT_RSA_SIGN"
  "rsa_oaep          rsa512.c    -DKAT_RSA_OAEP"
  "ecdsa_sign        ecc_kat.c   -DKAT_ECDSA_SIGN"
  "ecdsa_verify      ecc_kat.c   -DKAT_ECDSA_VERIFY"
  "x25519            ecc_kat.c   -DKAT_X25519"
  "psa_api           psa_api.c"
)

builds_reset_lib "$LIB"
for opt in $OPTS; do
  A=$(build_lib "$opt") || continue
  for entry in "${SELFTESTS[@]}"; do
    read -r prog tests <<< "$entry"
    build_one "$LIB" "$prog" "$opt" "$COMMIT" "$HERE/selftest_one.c" "${INC[@]}" -DSELF_TESTS="$tests" "$A"
  done
  for entry in "${KATS[@]}"; do
    read -r prog src defs <<< "$entry"
    build_one "$LIB" "$prog" "$opt" "$COMMIT" "$HERE/$src" $defs -I"$HERE" "${INC[@]}" "$A"
  done
done
