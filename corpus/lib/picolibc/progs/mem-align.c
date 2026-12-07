/* memcpy/memmove/memset/memcmp/strlen/strcpy/strchr on all small alignments and lengths,
 * checked against byte-at-a-time reference loops. main() returns 0 only on success. */
#include <stdio.h>
#include <string.h>
#include <stdint.h>

#define N 256
static unsigned char src[N + 64], dst[N + 64], ref[N + 64];

static void fill(unsigned char *p, size_t n, unsigned seed)
{
    for (size_t i = 0; i < n; i++) { seed = seed * 1103515245u + 12345u; p[i] = (unsigned char)(seed >> 16); }
}

static void ref_move(unsigned char *d, const unsigned char *s, size_t n)
{
    if (d < s) for (size_t i = 0; i < n; i++) d[i] = s[i];
    else for (size_t i = n; i-- > 0;) d[i] = s[i];
}

int main(void)
{
    int fails = 0;
    static const size_t lens[] = {0, 1, 2, 3, 4, 7, 8, 9, 15, 16, 31, 33, 64, 100, 129};
    const size_t nl = sizeof lens / sizeof lens[0];

    for (size_t so = 0; so < 4; so++)
        for (size_t dof = 0; dof < 5; dof++)
            for (size_t li = 0; li < nl; li++) {
                size_t len = lens[li], w = len + 16;   /* window: offsets < 8 plus guard bytes */
                fill(src, w, (unsigned)(so * 131 + dof * 17 + len));
                memset(dst, 0xa5, w); memset(ref, 0xa5, w);
                memcpy(dst + dof, src + so, len);
                for (size_t i = 0; i < len; i++) ref[dof + i] = src[so + i];
                if (memcmp(dst, ref, w)) { printf("FAIL memcpy so=%zu do=%zu len=%zu\n", so, dof, len); fails++; }

                /* overlapping memmove in both directions */
                fill(dst, w, (unsigned)len); memcpy(ref, dst, w);
                memmove(dst + dof, dst + so, len); ref_move(ref + dof, ref + so, len);
                if (memcmp(dst, ref, w)) { printf("FAIL memmove so=%zu do=%zu len=%zu\n", so, dof, len); fails++; }

                memset(dst + dof, (int)(so + 1), len);
                for (size_t i = 0; i < len; i++) ref[dof + i] = (unsigned char)(so + 1);
                if (memcmp(dst, ref, w) != 0) { printf("FAIL memset\n"); fails++; }

                /* memcmp sign and position of first difference */
                if (len) {
                    memcpy(ref, dst, w);
                    ref[dof + len - 1] ^= 0x80;
                    int c = memcmp(dst + dof, ref + dof, len);
                    int want = dst[dof + len - 1] < ref[dof + len - 1] ? -1 : 1;
                    if ((c < 0 ? -1 : 1) != want) { printf("FAIL memcmp\n"); fails++; }
                }
            }

    /* string functions on every alignment */
    char s[300], t[300];
    for (size_t off = 0; off < 8; off++)
        for (size_t li = 0; li < nl; li++) {
            size_t len = lens[li];
            for (size_t i = 0; i < len; i++) s[off + i] = (char)('a' + (i * 7 + off) % 26);
            s[off + len] = 0;
            if (strlen(s + off) != len) { printf("FAIL strlen off=%zu len=%zu\n", off, len); fails++; }
            strcpy(t + (7 - off), s + off);
            if (strcmp(t + (7 - off), s + off) || strlen(t + (7 - off)) != len) { printf("FAIL strcpy\n"); fails++; }
            char *z = strchr(s + off, 'z');
            char *zr = NULL;
            for (size_t i = 0; i < len; i++) if (s[off + i] == 'z') { zr = s + off + i; break; }
            if (z != zr) { printf("FAIL strchr off=%zu len=%zu\n", off, len); fails++; }
            if (strrchr(s + off, 0) != s + off + len) { printf("FAIL strrchr nul\n"); fails++; }
            if (len > 2 && strncmp(s + off, t + (7 - off), len - 1) != 0) { printf("FAIL strncmp\n"); fails++; }
            if (memchr(s + off, 0, len + 1) != s + off + len) { printf("FAIL memchr\n"); fails++; }
        }
    if (strstr("the quick brown fox", "own") == NULL || strspn("aaab", "a") != 3 || strcspn("abc;d", ";") != 3) { printf("FAIL misc\n"); fails++; }
    printf("mem-align: %d failures\n", fails);
    return fails != 0;
}
