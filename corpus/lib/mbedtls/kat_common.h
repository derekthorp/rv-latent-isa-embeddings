/* Shared helpers for the hand-written known-answer programs. */
#ifndef KAT_COMMON_H
#define KAT_COMMON_H
#include <stdio.h>
#include <string.h>
#include "kat_expected.h"

static int kat_failures;
#define CHECK(cond, what) do { if (!(cond)) { printf("FAIL %s (line %d)\n", what, __LINE__); kat_failures++; } \
                               else { printf("ok   %s\n", what); } } while (0)

/* Deterministic test data; must match pat() in gen_kat.py. */
static void pat(unsigned char *out, size_t n, unsigned seed)
{
    for (size_t i = 0; i < n; i++) {
        out[i] = (unsigned char) ((i * 167 + seed * 13 + (i >> 8)) & 0xff);
    }
}

static int kat_done(void)
{
    printf("%s: %d failures\n", kat_failures ? "FAIL" : "PASS", kat_failures);
    return kat_failures != 0;
}
#endif
